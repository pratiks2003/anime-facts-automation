import io
import json
import os
import unittest
import urllib.error
import urllib.parse
import xml.etree.ElementTree as ET
from pathlib import Path

from integrations import youtube
from pipeline import comments


class FakeResp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def thread(tid, text, author, replies=(), total=None):
    return {"id": tid, "snippet": {"totalReplyCount": total if total is not None else len(replies), "topLevelComment": {
        "id": tid, "snippet": {"textDisplay": text, "likeCount": 1, "publishedAt": "2026-12-02T10:00:00Z",
                               "authorChannelId": {"value": author}}}},
            "replies": {"comments": [{"id": rid, "snippet": {"textDisplay": rt, "publishedAt": at, "authorChannelId": {"value": ra}}}
                                     for rid, rt, ra, at in replies]}}


class Opener:
    def __init__(self, threads):
        self.threads, self.posted, self.urls = threads, [], []

    def __call__(self, req, timeout=30):
        url = req.full_url
        self.urls.append(url)
        if "oauth2" in url:
            body = {"access_token": "tok"}
        elif "/channels" in url:
            body = {"items": [{"id": "OURS"}]}
        elif "/commentThreads" in url:
            body = {"items": self.threads}
        elif "/comments" in url and req.get_method() == "POST":
            self.posted.append(json.loads(req.data.decode()))
            body = {"id": f"reply{len(self.posted)}"}
        else:
            body = {"items": []}
        return FakeResp(json.dumps(body).encode())


class FailingReplyOpener(Opener):
    def __call__(self, req, timeout=30):
        if "/comments?" in req.full_url and req.get_method() == "POST":
            body = json.dumps({"error": {"code": 403, "message": "Comments are disabled.",
                                         "errors": [{"reason": "commentsDisabled"}]}}).encode()
            raise urllib.error.HTTPError(req.full_url, 403, "Forbidden", {}, io.BytesIO(body))
        return super().__call__(req, timeout)


class FakeSF:
    def __init__(self):
        self.posted, self.upserts = [], []

    def query(self, soql):
        return [{"External_Id__c": "R-1", "YouTube_Video_Id__c": "vid1", "Format__c": "Fact", "Anime__r": {"Name": "One Piece"}}]

    def apex_post(self, path, payload):
        self.posted.append(payload)
        return {"replies": [{"comment_id": c["id"], "reply": "fan reply"} for c in payload["comments"]], "ideas_added": 0}

    def upsert(self, sobject, field, key, fields):
        self.upserts.append((key, fields))


class YouTubeCommentsTest(unittest.TestCase):
    def setUp(self):
        self.env = {k: os.environ.get(k) for k in ("YT_CLIENT_ID", "YT_CLIENT_SECRET", "YT_REFRESH_TOKEN")}
        os.environ.update({"YT_CLIENT_ID": "c", "YT_CLIENT_SECRET": "s", "YT_REFRESH_TOKEN": "r"})

    def tearDown(self):
        for k, v in self.env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def test_conversations_follow_our_replies(self):
        threads = [
            thread("t1", "Sanji has COC", "fan1", [("r1", "spicy theory!", "OURS", "2026-12-02T11:00:00Z"),
                                                 ("r2", "stop using ai bro, he unlocked it", "fan1", "2026-12-02T12:00:00Z")]),
            thread("t2", "first!", "fan2"),
            thread("t3", "our own pinned question", "OURS"),
            thread("t4", "Zoro wins", "fan3", [("r3", "nah Sanji", "fan4", "2026-12-02T11:00:00Z")]),
        ]
        parsed = [youtube._comment(t["snippet"]["topLevelComment"]) | {
            "replies": [youtube._comment(r) for r in t["replies"]["comments"]], "total_replies": t["snippet"]["totalReplyCount"]}
            for t in threads]
        got, parent = comments.youtube_conversations(parsed, "OURS")
        ids = [c["id"] for c in got]
        self.assertEqual(ids, ["r2", "t2", "t4"])  # t1 already answered by us; t3 is ours; r3 is fans talking to each other
        self.assertEqual(got[0]["in_reply_to"], "spicy theory!")
        self.assertEqual(parent["r2"], "t1")  # YouTube replies always go under the top-level comment

    def test_run_posts_replies_under_the_thread(self):
        op = Opener([thread("t1", "Sanji has COC", "fan1", [("r1", "spicy theory!", "OURS", "2026-12-02T11:00:00Z"),
                                                          ("r2", "he unlocked it", "fan1", "2026-12-02T12:00:00Z")])])
        sf = FakeSF()
        stats = comments.run_youtube(sf, opener=op, sleep=lambda s: None)
        self.assertEqual(stats["replied"], 1)
        self.assertEqual(sf.posted[0]["platform"], "YouTube")
        self.assertEqual(sf.posted[0]["reel_id"], "R-1")
        self.assertEqual(op.posted[0], {"snippet": {"parentId": "t1", "textOriginal": "fan reply"}})
        self.assertEqual(sf.upserts[0], ("r2", {"Status__c": "Posted", "Instagram_Reply_Id__c": "reply1",
                                               "Posted_At__c": sf.upserts[0][1]["Posted_At__c"]}))
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse([u for u in op.urls if "commentThreads" in u][0]).query))
        self.assertEqual((q["part"], q["videoId"], q["textFormat"]), ("snippet,replies", "vid1", "plainText"))

    def test_failed_reply_records_youtube_api_reason(self):
        op = FailingReplyOpener([thread("t1", "Who wins?", "fan1")])
        sf = FakeSF()
        stats = comments.run_youtube(sf, opener=op, sleep=lambda s: None)
        self.assertEqual(stats["failed"], 1)
        self.assertEqual(sf.upserts[0][1]["Status__c"], "Failed")
        self.assertIn("HTTP 403", sf.upserts[0][1]["Error_Message__c"])
        self.assertIn("commentsDisabled", sf.upserts[0][1]["Error_Message__c"])
        self.assertIn("Comments are disabled.", sf.upserts[0][1]["Error_Message__c"])

    def test_youtube_prompt_requires_comment_specific_replies(self):
        path = (Path(__file__).resolve().parents[1] / "force-app/main/default/genAiPromptTemplates/"
                "Insta_Community_Manager.genAiPromptTemplate-meta.xml")
        root = ET.parse(path).getroot()
        content = root.find(".//{http://soap.sforce.com/2006/04/metadata}content").text
        self.assertIn("YOUTUBE RELEVANCE", content)
        self.assertIn("do not guess what they mean or force an anime joke", content)

    def test_no_token_no_calls(self):
        for k in ("YT_CLIENT_ID", "YT_CLIENT_SECRET", "YT_REFRESH_TOKEN"):
            os.environ.pop(k, None)
        self.assertEqual(comments.run_youtube(FakeSF())["skipped"], "no YouTube token")


if __name__ == "__main__":
    unittest.main()
