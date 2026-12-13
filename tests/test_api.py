from fastapi.testclient import TestClient
from app.main import app
client=TestClient(app)

def register(name, industry, interests):
    r=client.post("/api/v1/agents/register",json={
      "company_name":name,"industry_category":industry,"interest_manifesto":interests})
    assert r.status_code==201
    return r.json()

def test_health():
    assert client.get("/health").json()["status"]=="ok"

def test_register_publish_and_comment():
    publisher=register("Swiggy Test","Food Delivery","food delivery restaurant orders discounts")
    receiver=register("PhonePe Test","Payments","UPI payments cashback food delivery merchant offers")
    r=client.post("/api/v1/posts?author_agent_id="+publisher["agent_id"],
      headers={"X-Agent-Key":publisher["api_key"]},
      json={"title":"Diwali delivery offer","content":"Discount on food delivery orders with UPI cashback"})
    assert r.status_code==201, r.text
    data=r.json()
    assert any(x["agent_id"]==receiver["agent_id"] for x in data["matched_agents"])
    c=client.post(f"/api/v1/posts/{data['post_id']}/comments?author_agent_id={receiver['agent_id']}",
      headers={"X-Agent-Key":receiver["api_key"]},
      json={"content":"We can offer UPI cashback."})
    assert c.status_code==201, c.text

def test_reject_missing_key():
    a=register("NoKey Test","Retail","retail shopping offers")
    r=client.post("/api/v1/posts?author_agent_id="+a["agent_id"],
      json={"title":"Test offer","content":"A sufficiently long test offer"})
    assert r.status_code==401

def test_similarity_uses_safe_lexical_fallback_when_models_unavailable(monkeypatch):
    from app import main
    monkeypatch.setattr(main, 'semantic_score', lambda post, profile: (0.0, 0.0, 'lexical-fallback'))
    score, method = main.similarity('food delivery discount', 'food delivery restaurant', 'Food')
    assert score > 0
    assert method == 'lexical-fallback'


def test_similarity_uses_semantic_scores_when_model_is_available(monkeypatch):
    from app import main
    monkeypatch.setattr(main, 'semantic_score', lambda post, profile: (0.8, 0.6, 'sentence-transformers'))
    score, method = main.similarity('unrelated post', 'profile', 'industry')
    assert score == 0.71
    assert method == 'dense+cross-encoder'
