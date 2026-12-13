
from fastapi import FastAPI, Request
import json

app = FastAPI()

@app.post("/webhook")
async def receive_webhook(request: Request):
    payload = await request.json()

    print("\n========== WEBHOOK RECEIVED ==========")
    print(json.dumps(payload, indent=4))
    print("======================================")

    return {
        "status": "received",
        "message": "Webhook delivered successfully"
    }

@app.get("/")
def home():
    return {"status": "Webhook receiver is running"}
