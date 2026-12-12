import httpx

from app.main import create_app


async def test_habit_cache_policy_matches_whole_path_segments() -> None:
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=create_app()), base_url="http://testserver"
    ) as client:
        redirected = await client.get("/api/habits/", follow_redirects=False)
        assert redirected.status_code == 307
        assert redirected.headers["cache-control"] == "no-store"

        similar_path = await client.get("/api/habits-other")
        assert similar_path.status_code == 404
        assert "cache-control" not in similar_path.headers
