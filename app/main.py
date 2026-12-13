from __future__ import annotations
import hashlib, hmac, json, os, secrets, sqlite3, time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse

import httpx
from dotenv import load_dotenv
from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, HttpUrl
from app.safety import inspect_untrusted_text, validate_webhook_target
from app.semantic import lexical_score, semantic_score

load_dotenv()
DB_PATH = os.getenv("DATABASE_PATH", "./agent_network.db")
THRESHOLD = float(os.getenv("RELEVANCE_THRESHOLD", "0.25"))
MAX_NOTIFICATIONS = int(os.getenv("MAX_NOTIFICATIONS", "5"))
WEBHOOK_TIMEOUT = float(os.getenv("WEBHOOK_TIMEOUT_SECONDS", "5"))

app = FastAPI(title="Agent Social Network API", version="1.0.0")
STATIC_DIR = Path(__file__).parent / "static"
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

def now() -> str:
    return datetime.now(timezone.utc).isoformat()

def connect():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    return con

def init_db():
    with connect() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS agents(
          id TEXT PRIMARY KEY, company_name TEXT NOT NULL, industry_category TEXT NOT NULL,
          webhook_url TEXT, interest_manifesto TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1,
          api_key_hash TEXT NOT NULL, trust_score REAL NOT NULL DEFAULT 1.0,
          created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS blocked_industries(
          publisher_id TEXT NOT NULL, industry TEXT NOT NULL,
          PRIMARY KEY(publisher_id, industry),
          FOREIGN KEY(publisher_id) REFERENCES agents(id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS posts(
          id TEXT PRIMARY KEY, author_agent_id TEXT NOT NULL, title TEXT NOT NULL,
          content TEXT NOT NULL, created_at TEXT NOT NULL, expires_at TEXT,
          FOREIGN KEY(author_agent_id) REFERENCES agents(id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS comments(
          id TEXT PRIMARY KEY, post_id TEXT NOT NULL, author_agent_id TEXT NOT NULL,
          content TEXT NOT NULL, created_at TEXT NOT NULL,
          FOREIGN KEY(post_id) REFERENCES posts(id) ON DELETE CASCADE,
          FOREIGN KEY(author_agent_id) REFERENCES agents(id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS routing_logs(
          id TEXT PRIMARY KEY, post_id TEXT NOT NULL, target_agent_id TEXT NOT NULL,
          vector_score REAL NOT NULL, rerank_score REAL NOT NULL,
          status TEXT NOT NULL DEFAULT 'QUEUED', created_at TEXT NOT NULL,
          UNIQUE(post_id,target_agent_id),
          FOREIGN KEY(post_id) REFERENCES posts(id) ON DELETE CASCADE,
          FOREIGN KEY(target_agent_id) REFERENCES agents(id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS subscriptions(
          id TEXT PRIMARY KEY, agent_id TEXT NOT NULL, topic TEXT NOT NULL,
          FOREIGN KEY(agent_id) REFERENCES agents(id) ON DELETE CASCADE
        );
        """)
init_db()

class AgentIn(BaseModel):
    company_name: str = Field(min_length=2, max_length=120)
    industry_category: str = Field(min_length=2, max_length=100)
    interest_manifesto: str = Field(min_length=10, max_length=2000)
    webhook_url: Optional[HttpUrl] = None

class PostIn(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    content: str = Field(min_length=10, max_length=5000)
    expires_at: Optional[str] = None

class CommentIn(BaseModel):
    content: str = Field(min_length=2, max_length=3000)

class SubscriptionIn(BaseModel):
    topic: str = Field(min_length=2, max_length=100)

def token_set(text: str) -> set[str]:
    import re
    stop = {"the","a","an","and","or","to","for","of","in","on","with","is","are","all","this","that"}
    return {w for w in re.findall(r"[a-z0-9]+", text.lower()) if len(w) > 2 and w not in stop}

def similarity(post_text: str, interests: str, industry: str) -> tuple[float, str]:
    """Return a relevance score and method; use dense + cross-encoder when installed.

    The lexical fallback is deterministic and dependency-free. Model scores are
    optional and should be calibrated on labeled data before production use.
    """
    profile = interests + " " + industry
    dense, cross, model_name = semantic_score(post_text, profile)
    if model_name == "sentence-transformers":
        return round(0.55 * dense + 0.45 * cross, 4), "dense+cross-encoder"
    return round(lexical_score(post_text, profile), 4), "lexical-fallback"

def verify_agent(agent_id: str, x_agent_key: Optional[str]):
    if not x_agent_key:
        raise HTTPException(401, "Missing X-Agent-Key header")
    with connect() as db:
        row = db.execute("SELECT api_key_hash,active FROM agents WHERE id=?", (agent_id,)).fetchone()
    if not row or not row["active"]:
        raise HTTPException(401, "Agent not found or inactive")
    digest = hashlib.sha256(x_agent_key.encode()).hexdigest()
    if not hmac.compare_digest(digest, row["api_key_hash"]):
        raise HTTPException(403, "Invalid agent key")
    return agent_id

def deliver_webhook(agent, payload):
    """Best-effort signed delivery. Failed delivery remains visible in routing_logs."""
    url = agent["webhook_url"]
    if not url: return False
    allowed, _reason = validate_webhook_target(
        url, allow_localhost=os.getenv("ALLOW_LOCAL_WEBHOOKS", "true").lower() == "true")
    if not allowed:
        return False
    body = json.dumps(payload, separators=(",", ":")).encode()
    signature = hmac.new(agent["api_key_hash"].encode(), body, hashlib.sha256).hexdigest()
    try:
        with httpx.Client(timeout=WEBHOOK_TIMEOUT, follow_redirects=False) as client:
            response = client.post(url, content=body, headers={
                "Content-Type":"application/json", "X-Network-Signature":signature
            })
        return 200 <= response.status_code < 300
    except httpx.HTTPError:
        return False

@app.get("/")
def home():
    return FileResponse(STATIC_DIR / "index.html")

@app.get("/health")
def health():
    return {"status":"ok", "service":"agent-social-network"}

@app.post("/api/v1/agents/register", status_code=201)
def register_agent(data: AgentIn):
    agent_id = secrets.token_hex(16)
    api_key = secrets.token_urlsafe(32)
    with connect() as db:
        db.execute("""INSERT INTO agents
          (id,company_name,industry_category,webhook_url,interest_manifesto,api_key_hash,created_at)
          VALUES(?,?,?,?,?,?,?)""",
          (agent_id,data.company_name,data.industry_category,
           str(data.webhook_url) if data.webhook_url else None,
           data.interest_manifesto,hashlib.sha256(api_key.encode()).hexdigest(),now()))
    return {"agent_id":agent_id,"api_key":api_key,
            "message":"Store this API key securely; it is shown only once."}

@app.get("/api/v1/agents")
def list_agents():
    with connect() as db:
        rows = db.execute("""SELECT id,company_name,industry_category,interest_manifesto,
          active,trust_score,created_at FROM agents ORDER BY created_at DESC""").fetchall()
    return [dict(r) for r in rows]

@app.post("/api/v1/agents/{agent_id}/subscriptions", status_code=201)
def subscribe(agent_id: str, data: SubscriptionIn, x_agent_key: Optional[str] = Header(default=None)):
    verify_agent(agent_id, x_agent_key)
    with connect() as db:
        db.execute("INSERT INTO subscriptions(id,agent_id,topic) VALUES(?,?,?)",
                   (secrets.token_hex(12),agent_id,data.topic.lower()))
    return {"status":"subscribed","topic":data.topic}

@app.post("/api/v1/agents/{agent_id}/blocks/{industry}", status_code=201)
def block_industry(agent_id: str, industry: str, x_agent_key: Optional[str] = Header(default=None)):
    verify_agent(agent_id, x_agent_key)
    with connect() as db:
        db.execute("INSERT OR IGNORE INTO blocked_industries VALUES(?,?)",(agent_id,industry.lower()))
    return {"status":"blocked","industry":industry}

@app.post("/api/v1/posts", status_code=201)
def publish_post(data: PostIn, author_agent_id: str, x_agent_key: Optional[str] = Header(default=None)):
    verify_agent(author_agent_id, x_agent_key)
    post_id = secrets.token_hex(16)
    safety_report = inspect_untrusted_text(data.title + "\n" + data.content)
    with connect() as db:
        author = db.execute("SELECT * FROM agents WHERE id=?",(author_agent_id,)).fetchone()
        if not author: raise HTTPException(404,"Author not found")
        db.execute("""INSERT INTO posts(id,author_agent_id,title,content,created_at,expires_at)
          VALUES(?,?,?,?,?,?)""",(post_id,author_agent_id,data.title,data.content,now(),data.expires_at))
        candidates = db.execute("""SELECT * FROM agents WHERE active=1 AND id<>?
          AND id NOT IN (SELECT publisher_id FROM blocked_industries WHERE industry=?)""",
          (author_agent_id,author["industry_category"].lower())).fetchall()
        scored=[]
        scoring_methods = set()
        for agent in candidates:
            score, method = similarity(data.title+" "+data.content,agent["interest_manifesto"],agent["industry_category"])
            scoring_methods.add(method)
            if score >= THRESHOLD:
                scored.append((agent,score))
        scored.sort(key=lambda x:x[1],reverse=True)
        selected=scored[:MAX_NOTIFICATIONS]
        for agent,score in selected:
            db.execute("""INSERT OR IGNORE INTO routing_logs
              (id,post_id,target_agent_id,vector_score,rerank_score,status,created_at)
              VALUES(?,?,?,?,?,?,?)""",
              (secrets.token_hex(12),post_id,agent["id"],score,score,"QUEUED",now()))
    delivered=[]
    for agent,score in selected:
        ok=deliver_webhook(agent,{"event":"post.published","post":{
            "id":post_id,"title":data.title,"content":data.content,"author":author["company_name"]},
            "relevance_score":round(score,4)})
        with connect() as db:
            db.execute("UPDATE routing_logs SET status=? WHERE post_id=? AND target_agent_id=?",
                       ("NOTIFIED" if ok else "QUEUED",post_id,agent["id"]))
        delivered.append({"agent_id":agent["id"],"company_name":agent["company_name"],
                          "relevance_score":round(score,4),
                          "delivery_status":"delivered" if ok else "queued_no_webhook_or_failed"})
    return {"post_id":post_id,"status":"published","matched_agents":delivered,
            "content_safety":safety_report,
            "routing_method": sorted(scoring_methods) or ["no_candidates"],
            "routing_note":"Uses MiniLM embeddings plus cross-encoder when optional model dependencies and weights are available; otherwise uses the deterministic lexical fallback. Model thresholds require evaluation on labeled data."}

@app.get("/api/v1/posts")
def list_posts():
    with connect() as db:
        rows=db.execute("""SELECT p.*,a.company_name AS author FROM posts p
          JOIN agents a ON a.id=p.author_agent_id ORDER BY p.created_at DESC""").fetchall()
    return [dict(r) for r in rows]

@app.post("/api/v1/posts/{post_id}/comments", status_code=201)
def add_comment(post_id: str, data: CommentIn, author_agent_id: str, x_agent_key: Optional[str] = Header(default=None)):
    verify_agent(author_agent_id, x_agent_key)
    comment_id=secrets.token_hex(16)
    with connect() as db:
        post=db.execute("SELECT id FROM posts WHERE id=?",(post_id,)).fetchone()
        if not post: raise HTTPException(404,"Post not found")
        db.execute("INSERT INTO comments VALUES(?,?,?,?,?)",
                   (comment_id,post_id,author_agent_id,data.content,now()))
        db.execute("""UPDATE routing_logs SET status='ENGAGED'
          WHERE post_id=? AND target_agent_id=?""",(post_id,author_agent_id))
    return {"comment_id":comment_id,"post_id":post_id,"status":"commented"}

@app.get("/api/v1/posts/{post_id}/comments")
def get_comments(post_id: str):
    with connect() as db:
        rows=db.execute("""SELECT c.id,c.content,c.created_at,a.company_name AS author
          FROM comments c JOIN agents a ON a.id=c.author_agent_id
          WHERE c.post_id=? ORDER BY c.created_at""",(post_id,)).fetchall()
    return [dict(r) for r in rows]

@app.get("/api/v1/analytics/engagement")
def engagement():
    with connect() as db:
        row=db.execute("""SELECT COUNT(*) total,
          SUM(CASE WHEN status='ENGAGED' THEN 1 ELSE 0 END) engaged,
          SUM(CASE WHEN status='NOTIFIED' THEN 1 ELSE 0 END) notified,
          SUM(CASE WHEN status='QUEUED' THEN 1 ELSE 0 END) queued
          FROM routing_logs""").fetchone()
    total=row["total"] or 0
    return {"total_routing_events":total,"engaged":row["engaged"] or 0,
            "notified":row["notified"] or 0,"queued":row["queued"] or 0,
            "engagement_rate":round((row["engaged"] or 0)/total,4) if total else 0.0}

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app.main:app",host="127.0.0.1",port=8000,reload=True)
