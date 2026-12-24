PASSWORD = "mock-pass-123"
NEW = "next-pass-456"


async def signup(client, **extra):
    response = await client.post("auth/register", json={
        "username": "测试用户", "password": PASSWORD, **extra,
    })
    assert response.status_code == 200, response.text
    return response.json()
