# Bolna → Slack Call Alert Integration

Sends a Slack notification whenever a Bolna Voice AI call ends, including the **execution ID**, **agent ID**, **duration**, and **transcript**.

## Architecture

```
Bolna (call ends) ──POST webhook──▶ Flask Server (/webhook/bolna) ──POST──▶ Slack Incoming Webhook
```

1. Configure a webhook URL in the Bolna agent's **Analytics Tab** pointing to this server.
2. Bolna POSTs execution data on every call status change.
3. The server filters for terminal statuses (`completed`, `failed`, `error`, `canceled`, `no-answer`, `busy`) and sends a formatted Slack message.

## Prerequisites

- Python 3.9+
- A **Bolna** account with an agent ([platform.bolna.ai](https://platform.bolna.ai/))
- A **Slack** workspace with an Incoming Webhook URL

## Quick Start

### 1. Clone & install

```bash
cd bolna
python -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

### 2. Configure environment

```bash
cp .env.example .env
# Edit .env with your Slack Incoming Webhook URL
```

| Variable | Description |
|---|---|
| `SLACK_WEBHOOK_URL` | Slack Incoming Webhook URL (required) |
| `BOLNA_API_KEY` | Bolna API key (optional, for future use) |
| `PORT` | Server port (default: `8000`) |

### 3. Set up Slack Incoming Webhook

1. Go to [api.slack.com/apps](https://api.slack.com/apps) and create or select an app.
2. Navigate to **Incoming Webhooks** → toggle **Activate Incoming Webhooks** to **On**.
3. Click **Add New Webhook to Workspace** and select a channel.
4. Copy the webhook URL and paste it into `.env` as `SLACK_WEBHOOK_URL`.

### 4. Run the server

```bash
# Development
python app.py

# Production
gunicorn app:app --bind 0.0.0.0:8000
```

### 5. Expose the server (for development)

Bolna needs a public URL. Use [ngrok](https://ngrok.com/) or a similar tool:

```bash
ngrok http 8000
```

Copy the `https://xxxx.ngrok-free.app` URL.

### 6. Configure Bolna webhook

1. Open your agent on [platform.bolna.ai](https://platform.bolna.ai/).
2. Go to the **Analytics Tab**.
3. In **"Push all execution data to webhook"**, enter:
   ```
   https://xxxx.ngrok-free.app/webhook/bolna
   ```
4. Click **Save Agent**.

You can also use the template agent `d311e737-70e6-4075-bef6-c0ef3a7026b4` — clone it, then add the webhook URL.

### 7. Test

Make a test call via the Bolna dashboard or API. When the call ends, you should see a Slack notification like:

> **Bolna Call Ended**
>
> **Execution ID:** `4c06b4d1-...`
> **Agent ID:** `3c90c3cc-...`
> **Duration:** `1m 23s`
> **Status:** `completed`
>
> **Transcript:**
> ```
> Agent: Hello, how can I help you today?
> User: I'd like to know about your services...
> ```

## API Endpoints

| Method | Path | Description | Status Codes |
|---|---|---|---|
| `POST` | `/webhook/bolna` | Receives Bolna webhook payloads | `200` success/ignored, `400` bad JSON, `500` Slack failure |
| `GET` | `/health` | Health check | `200` |

## Running Tests

```bash
source venv/bin/activate
python -m pytest test_app.py -v
```

41 tests covering: duration formatting, health endpoint, payload validation, status filtering, Slack integration, error handling.

## Project Structure

```
bolna/
├── app.py              # Flask server — webhook handler & Slack integration
├── test_app.py         # 41 unit/integration tests (pytest)
├── requirements.txt    # Python dependencies
├── .env.example        # Environment variable template
├── .gitignore          # Git ignore rules
└── README.md           # This file
```
