import json
import os
import sys
import httpx


def main() -> int:
    base_url = os.getenv("TRIKLZ27_BASE_URL", "https://triklz27.ru/v1").rstrip("/")
    api_key = os.getenv("TRIKLZ27_API_KEY", "").strip()
    if not api_key:
        print("ERROR: TRIKLZ27_API_KEY is empty in .env")
        return 1

    report: dict[str, object] = {"base_url": base_url, "probes": {}}

    with httpx.Client(timeout=25.0) as client:
        r_models = client.get(f"{base_url}/models", headers={"Authorization": f"Bearer {api_key}"})
        report["models_status"] = r_models.status_code
        if r_models.status_code == 200:
            report["models_count"] = len(r_models.json().get("data", []))

        r_oai = client.post(
            f"{base_url}/chat/completions",
            headers={"Authorization": f"Bearer {api_key}"},
            json={
                "model": "claude-haiku-4-5",
                "max_tokens": 16,
                "messages": [{"role": "user", "content": "Reply with OK"}],
            },
        )
        report["probes"]["openai_chat"] = {"status": r_oai.status_code, "body": r_oai.text[:250]}

        r_ant = client.post(
            f"{base_url}/messages",
            headers={"x-api-key": api_key, "anthropic-version": "2023-06-01"},
            json={
                "model": "claude-haiku-4-5",
                "max_tokens": 16,
                "messages": [{"role": "user", "content": "Reply with OK"}],
            },
        )
        report["probes"]["anthropic_v1_messages"] = {"status": r_ant.status_code, "body": r_ant.text[:250]}

    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())