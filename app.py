import os
import logging
import requests
from flask import Flask, request, jsonify
from dotenv import load_dotenv

load_dotenv()

app = Flask(__name__)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger(__name__)

SLACK_WEBHOOK_URL = os.environ.get("SLACK_WEBHOOK_URL")

# Call statuses that indicate a call has ended
CALL_ENDED_STATUSES = {"completed", "failed", "error", "canceled", "no-answer", "busy"}


def format_duration(seconds):
    """Format seconds into a human-readable string."""
    if seconds is None:
        return "N/A"
    seconds = int(seconds)
    minutes, secs = divmod(seconds, 60)
    if minutes > 0:
        return f"{minutes}m {secs}s"
    return f"{secs}s"


SLACK_ERROR_HINTS = {
    "no_team": "Webhook URL points to a non-existent workspace — regenerate it in Slack app settings",
    "no_service": "Webhook is disabled or removed — re-enable Incoming Webhooks in your Slack app",
    "no_service_id": "Webhook URL is malformed — check the URL format",
    "invalid_token": "Webhook token is expired or revoked — create a new webhook",
    "no_text": "Message payload is missing text — this is a bug in the code",
    "channel_not_found": "Target channel was deleted or renamed — update the webhook",
    "channel_is_archived": "Target channel is archived — unarchive it or create a new webhook",
    "action_prohibited": "Admin has restricted posting via webhooks to this channel",
    "no_active_hooks": "Incoming Webhooks are disabled for this Slack app — toggle them on",
    "posting_to_general_channel_denied": "Posting to #general is restricted — use a different channel",
    "too_many_attachments": "Message has too many attachments (max 100)",
}


def _slack_error_hint(status_code, body):
    """Return a human-readable hint for a Slack error response."""
    body = (body or "").strip()
    hint = SLACK_ERROR_HINTS.get(body)
    if hint:
        return f"Slack {status_code} '{body}': {hint}"
    return f"Slack returned HTTP {status_code}: {body}"


def send_slack_alert(execution_data):
    """Send a Slack alert with call-ended details using Incoming Webhook."""
    if not SLACK_WEBHOOK_URL:
        logger.error("SLACK_WEBHOOK_URL is not configured")
        return False, "SLACK_WEBHOOK_URL is not configured — set it in .env"

    execution_id = execution_data.get("id", "N/A")
    agent_id = execution_data.get("agent_id", "N/A")

    # Duration from telephony_data, fallback to conversation_time
    telephony_data = execution_data.get("telephony_data") or {}
    duration_seconds = telephony_data.get("duration")
    if duration_seconds is None:
        duration_seconds = execution_data.get("conversation_time")

    transcript = execution_data.get("transcript") or "No transcript available"
    status = execution_data.get("status", "unknown")

    # Truncate transcript for Slack readability (max ~3000 chars)
    max_transcript_len = 3000
    if len(transcript) > max_transcript_len:
        transcript = transcript[:max_transcript_len] + "... [truncated]"

    slack_payload = {
        "blocks": [
            {
                "type": "header",
                "text": {
                    "type": "plain_text",
                    "text": ":phone: Bolna Call Ended",
                    "emoji": True,
                },
            },
            {
                "type": "section",
                "fields": [
                    {
                        "type": "mrkdwn",
                        "text": f"*Execution ID:*\n`{execution_id}`",
                    },
                    {
                        "type": "mrkdwn",
                        "text": f"*Agent ID:*\n`{agent_id}`",
                    },
                    {
                        "type": "mrkdwn",
                        "text": f"*Duration:*\n{format_duration(duration_seconds)}",
                    },
                    {
                        "type": "mrkdwn",
                        "text": f"*Status:*\n{status}",
                    },
                ],
            },
            {"type": "divider"},
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": f"*Transcript:*\n```{transcript}```",
                },
            },
        ],
        "text": f"Bolna call ended — Execution {execution_id} | Agent {agent_id} | Duration {format_duration(duration_seconds)}",
    }

    try:
        resp = requests.post(  # noqa: S113
            SLACK_WEBHOOK_URL,
            json=slack_payload,
            timeout=10,
        )
        if resp.status_code == 200 and resp.text == "ok":
            logger.info("Slack alert sent for execution %s", execution_id)
            return True, None
        else:
            error_msg = _slack_error_hint(resp.status_code, resp.text)
            logger.error(
                "Slack API error: status=%s body=%s — %s",
                resp.status_code, resp.text, error_msg,
            )
            return False, error_msg
    except requests.RequestException as e:
        logger.error("Failed to send Slack alert: %s", e)
        return False, f"Network error: {e}"


@app.route("/webhook/bolna", methods=["POST"])
def bolna_webhook():
    """
    Receive Bolna webhook POST requests.

    Bolna sends execution data on every call status change.
    We filter for call-ended statuses and send a Slack alert.
    """
    data = request.get_json(silent=True)
    if not data:
        return jsonify({"error": "Invalid JSON payload"}), 400

    execution_id = data.get("id", "unknown")
    status = data.get("status", "")

    logger.info(
        "Received webhook — execution=%s status=%s",
        execution_id,
        status,
    )

    if status not in CALL_ENDED_STATUSES:
        logger.info("Ignoring non-terminal status: %s", status)
        return jsonify({"message": "Ignored, call not ended yet"}), 200

    success, error_detail = send_slack_alert(data)

    if success:
        return jsonify({"message": "Slack alert sent"}), 200
    else:
        return jsonify({"error": "Failed to send Slack alert", "detail": error_detail}), 500


@app.route("/health", methods=["GET"])
def health():
    """Health check endpoint."""
    return jsonify({"status": "ok"}), 200


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8000))
    app.run(host="0.0.0.0", port=port)
