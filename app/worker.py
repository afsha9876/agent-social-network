"""Redis Streams worker for production webhook delivery.
Run: python -m app.worker. Requires redis and a PostgreSQL-backed delivery adapter.
The worker demonstrates durable event consumption and bounded retry/dead-letter flow.
"""
import json, os, time
from redis import Redis

REDIS_URL=os.getenv("REDIS_URL","redis://localhost:6379/0")
STREAM=os.getenv("POST_STREAM","post.published")
GROUP=os.getenv("POST_GROUP","routing-workers")
CONSUMER=os.getenv("WORKER_NAME","worker-1")
DEAD= os.getenv("DEAD_LETTER_STREAM","post.dead-letter")

def main():
    r=Redis.from_url(REDIS_URL,decode_responses=True)
    try: r.xgroup_create(STREAM,GROUP,id="0",mkstream=True)
    except Exception as e:
        if "BUSYGROUP" not in str(e): raise
    while True:
        batches=r.xreadgroup(GROUP,CONSUMER,{STREAM: ">"},count=10,block=5000)
        for _,events in batches:
            for event_id, fields in events:
                try:
                    payload=json.loads(fields["payload"])
                    # Routing handler is intentionally a separate adapter boundary:
                    # persist routing decisions and enqueue per-target delivery jobs here.
                    if not payload.get("post_id") or not payload.get("author_agent_id"):
                        raise ValueError("Invalid post.published event")
                    r.xadd("post.routing.ready",{"payload":json.dumps(payload)})
                    r.xack(STREAM,GROUP,event_id)
                except Exception as exc:
                    attempts=int(fields.get("attempts","0"))+1
                    if attempts>=5:
                        r.xadd(DEAD,{"original_event_id":event_id,"error":str(exc),"payload":fields.get("payload","{}")})
                        r.xack(STREAM,GROUP,event_id)
                    else:
                        time.sleep(min(2**attempts,30))
                        r.xadd(STREAM,{"payload":fields.get("payload","{}"),"attempts":str(attempts)})
                        r.xack(STREAM,GROUP,event_id)

if __name__=="__main__": main()
