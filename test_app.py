import pytest
import requests
from unittest.mock import patch, MagicMock
from app import app, format_duration, send_slack_alert, CALL_ENDED_STATUSES


@pytest.fixture
def client():
    app.config["TESTING"] = True
    with app.test_client() as client:
        yield client


# ─── Sample payloads ───

COMPLETED_CALL = {
    "id": "4c06b4d1-4096-4561-919a-4f94539c8d4a",
    "agent_id": "d311e737-70e6-4075-bef6-c0ef3a7026b4",
    "conversation_time": 95,
    "status": "completed",
    "transcript": "Agent: Hello!\nUser: Hi there.",
    "telephony_data": {
        "duration": 95,
        "to_number": "+911234567890",
        "from_number": "+919876543210",
    },
}

FAILED_CALL = {
    "id": "fail-001",
    "agent_id": "d311e737-70e6-4075-bef6-c0ef3a7026b4",
    "conversation_time": 0,
    "status": "failed",
    "transcript": "",
    "telephony_data": {"duration": 0},
}

IN_PROGRESS_CALL = {
    "id": "prog-001",
    "agent_id": "d311e737-70e6-4075-bef6-c0ef3a7026b4",
    "status": "in-progress",
}


# ─── format_duration tests ───


class TestFormatDuration:
    def test_none_returns_na(self):
        assert format_duration(None) == "N/A"

    def test_zero_seconds(self):
        assert format_duration(0) == "0s"

    def test_seconds_only(self):
        assert format_duration(45) == "45s"

    def test_minutes_and_seconds(self):
        assert format_duration(95) == "1m 35s"

    def test_exact_minute(self):
        assert format_duration(60) == "1m 0s"

    def test_large_duration(self):
        assert format_duration(3661) == "61m 1s"

    def test_float_input(self):
        assert format_duration(42.7) == "42s"


# ─── Health endpoint tests ───


class TestHealthEndpoint:
    def test_health_returns_200(self, client):
        resp = client.get("/health")
        assert resp.status_code == 200
        assert resp.get_json() == {"status": "ok"}

    def test_health_post_not_allowed(self, client):
        resp = client.post("/health")
        assert resp.status_code == 405


# ─── Webhook endpoint — payload validation ───


class TestWebhookValidation:
    def test_invalid_json(self, client):
        resp = client.post(
            "/webhook/bolna",
            data="not json",
            content_type="application/json",
        )
        assert resp.status_code == 400
        assert resp.get_json()["error"] == "Invalid JSON payload"

    def test_empty_body(self, client):
        resp = client.post(
            "/webhook/bolna",
            data="",
            content_type="application/json",
        )
        assert resp.status_code == 400

    def test_missing_content_type(self, client):
        resp = client.post("/webhook/bolna", data='{"status": "completed"}')
        assert resp.status_code == 400


# ─── Webhook endpoint — status filtering ───


class TestStatusFiltering:
    @pytest.mark.parametrize(
        "status",
        ["in-progress", "queued", "scheduled", "rescheduled", "initiated", "ringing"],
    )
    def test_non_terminal_statuses_ignored(self, client, status):
        resp = client.post(
            "/webhook/bolna",
            json={"id": "test-1", "status": status},
        )
        assert resp.status_code == 200
        assert resp.get_json()["message"] == "Ignored, call not ended yet"

    @pytest.mark.parametrize("status", list(CALL_ENDED_STATUSES))
    @patch("app.send_slack_alert", return_value=(True, None))
    def test_terminal_statuses_trigger_alert(self, mock_alert, client, status):
        resp = client.post(
            "/webhook/bolna",
            json={"id": "test-1", "agent_id": "agent-1", "status": status},
        )
        assert resp.status_code == 200
        assert resp.get_json()["message"] == "Slack alert sent"
        mock_alert.assert_called_once()

    def test_empty_status_ignored(self, client):
        resp = client.post(
            "/webhook/bolna",
            json={"id": "test-1", "status": ""},
        )
        assert resp.status_code == 200
        assert "Ignored" in resp.get_json()["message"]

    def test_missing_status_ignored(self, client):
        resp = client.post(
            "/webhook/bolna",
            json={"id": "test-1"},
        )
        assert resp.status_code == 200
        assert "Ignored" in resp.get_json()["message"]


# ─── Webhook endpoint — Slack integration ───


class TestSlackIntegration:
    @patch("app.send_slack_alert", return_value=(True, None))
    def test_completed_call_sends_alert(self, mock_alert, client):
        resp = client.post("/webhook/bolna", json=COMPLETED_CALL)
        assert resp.status_code == 200
        assert resp.get_json()["message"] == "Slack alert sent"
        called_data = mock_alert.call_args[0][0]
        assert called_data["id"] == COMPLETED_CALL["id"]
        assert called_data["agent_id"] == COMPLETED_CALL["agent_id"]

    @patch("app.send_slack_alert", return_value=(True, None))
    def test_failed_call_sends_alert(self, mock_alert, client):
        resp = client.post("/webhook/bolna", json=FAILED_CALL)
        assert resp.status_code == 200
        mock_alert.assert_called_once()

    @patch("app.send_slack_alert", return_value=(False, "Slack 404 'no_team': Webhook URL points to a non-existent workspace"))
    def test_slack_failure_returns_500(self, mock_alert, client):
        resp = client.post("/webhook/bolna", json=COMPLETED_CALL)
        assert resp.status_code == 500
        body = resp.get_json()
        assert body["error"] == "Failed to send Slack alert"
        assert "detail" in body
        assert "no_team" in body["detail"]


# ─── send_slack_alert unit tests ───


class TestSendSlackAlert:
    @patch("app.SLACK_WEBHOOK_URL", None)
    def test_returns_false_when_no_url(self):
        success, detail = send_slack_alert(COMPLETED_CALL)
        assert success is False
        assert "not configured" in detail

    @patch("app.SLACK_WEBHOOK_URL", "")
    def test_returns_false_when_empty_url(self):
        success, detail = send_slack_alert(COMPLETED_CALL)
        assert success is False
        assert "not configured" in detail

    @patch("app.SLACK_WEBHOOK_URL", "https://hooks.slack.com/services/T/B/X")
    @patch("app.requests.post")
    def test_successful_post(self, mock_post):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.text = "ok"
        mock_post.return_value = mock_resp

        success, detail = send_slack_alert(COMPLETED_CALL)

        assert success is True
        assert detail is None
        mock_post.assert_called_once()
        call_kwargs = mock_post.call_args
        payload = call_kwargs.kwargs["json"] if "json" in call_kwargs.kwargs else call_kwargs[1]["json"]
        # Verify required fields are in the payload
        assert "blocks" in payload
        assert "text" in payload
        assert COMPLETED_CALL["id"] in payload["text"]
        assert COMPLETED_CALL["agent_id"] in payload["text"]

    @patch("app.SLACK_WEBHOOK_URL", "https://hooks.slack.com/services/T/B/X")
    @patch("app.requests.post")
    def test_slack_api_error(self, mock_post):
        mock_resp = MagicMock()
        mock_resp.status_code = 403
        mock_resp.text = "invalid_token"
        mock_post.return_value = mock_resp

        success, detail = send_slack_alert(COMPLETED_CALL)
        assert success is False
        assert "invalid_token" in detail

    @patch("app.SLACK_WEBHOOK_URL", "https://hooks.slack.com/services/T/B/X")
    @patch("app.requests.post", side_effect=requests.RequestException("Connection refused"))
    def test_network_error(self, mock_post):
        success, detail = send_slack_alert(COMPLETED_CALL)
        assert success is False
        assert "Network error" in detail

    @patch("app.SLACK_WEBHOOK_URL", "https://hooks.slack.com/services/T/B/X")
    @patch("app.requests.post")
    def test_no_team_error_gives_hint(self, mock_post):
        mock_resp = MagicMock()
        mock_resp.status_code = 404
        mock_resp.text = "no_team"
        mock_post.return_value = mock_resp

        success, detail = send_slack_alert(COMPLETED_CALL)
        assert success is False
        assert "non-existent workspace" in detail

    @patch("app.SLACK_WEBHOOK_URL", "https://hooks.slack.com/services/T/B/X")
    @patch("app.requests.post")
    def test_duration_from_telephony_data(self, mock_post):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.text = "ok"
        mock_post.return_value = mock_resp

        send_slack_alert(COMPLETED_CALL)

        payload = mock_post.call_args.kwargs["json"]
        assert "1m 35s" in payload["text"]

    @patch("app.SLACK_WEBHOOK_URL", "https://hooks.slack.com/services/T/B/X")
    @patch("app.requests.post")
    def test_duration_fallback_to_conversation_time(self, mock_post):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.text = "ok"
        mock_post.return_value = mock_resp

        data = {
            "id": "test-1",
            "agent_id": "agent-1",
            "conversation_time": 42,
            "status": "completed",
            "transcript": "Hello",
        }
        send_slack_alert(data)

        payload = mock_post.call_args.kwargs["json"]
        assert "42s" in payload["text"]

    @patch("app.SLACK_WEBHOOK_URL", "https://hooks.slack.com/services/T/B/X")
    @patch("app.requests.post")
    def test_no_duration_shows_na(self, mock_post):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.text = "ok"
        mock_post.return_value = mock_resp

        data = {"id": "test-1", "agent_id": "agent-1", "status": "completed"}
        send_slack_alert(data)

        payload = mock_post.call_args.kwargs["json"]
        assert "N/A" in payload["text"]

    @patch("app.SLACK_WEBHOOK_URL", "https://hooks.slack.com/services/T/B/X")
    @patch("app.requests.post")
    def test_empty_transcript_shows_default(self, mock_post):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.text = "ok"
        mock_post.return_value = mock_resp

        data = {
            "id": "test-1",
            "agent_id": "agent-1",
            "status": "completed",
            "transcript": "",
        }
        send_slack_alert(data)

        payload = mock_post.call_args.kwargs["json"]
        transcript_block = payload["blocks"][3]
        assert "No transcript available" in transcript_block["text"]["text"]

    @patch("app.SLACK_WEBHOOK_URL", "https://hooks.slack.com/services/T/B/X")
    @patch("app.requests.post")
    def test_long_transcript_truncated(self, mock_post):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.text = "ok"
        mock_post.return_value = mock_resp

        data = {
            "id": "test-1",
            "agent_id": "agent-1",
            "status": "completed",
            "transcript": "A" * 5000,
        }
        send_slack_alert(data)

        payload = mock_post.call_args.kwargs["json"]
        transcript_block = payload["blocks"][3]
        assert "... [truncated]" in transcript_block["text"]["text"]

    @patch("app.SLACK_WEBHOOK_URL", "https://hooks.slack.com/services/T/B/X")
    @patch("app.requests.post")
    def test_payload_has_correct_block_structure(self, mock_post):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.text = "ok"
        mock_post.return_value = mock_resp

        send_slack_alert(COMPLETED_CALL)

        payload = mock_post.call_args.kwargs["json"]
        blocks = payload["blocks"]
        assert len(blocks) == 4
        assert blocks[0]["type"] == "header"
        assert blocks[1]["type"] == "section"
        assert len(blocks[1]["fields"]) == 4
        assert blocks[2]["type"] == "divider"
        assert blocks[3]["type"] == "section"
