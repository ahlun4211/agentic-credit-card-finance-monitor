# Deploying the Agent to Google Cloud

While the Agentic Credit Card Finance Monitor is designed for secure, local execution, you can deploy it to Google Cloud for fully autonomous, scheduled execution.

The recommended architecture uses **Cloud Run Jobs** triggered by **Cloud Scheduler**.

## The Authentication Hurdle (Important)

Because this agent reads a personal Gmail inbox, it relies on User OAuth (`credentials.json`), not a standard Service Account. Cloud Run does not have a graphical interface to open a browser for the OAuth consent screen.

**The Solution:** You must run the agent **locally once** to generate the `token.json` file. You will then upload both `credentials.json` and `token.json` to Google Secret Manager so the Cloud Run instance can mount them securely at runtime.

## Step 1: Create the Dockerfile

Because the agent uses the Model Context Protocol (MCP) which relies on `npx` to run the official Google Workspace MCP server, your container needs both Python and Node.js.

Create a `Dockerfile` in your project root:

```dockerfile
# Use an official Python runtime as a parent image
FROM python:3.11-slim

# Install Node.js and npm (Required for the MCP server sub-process)
RUN apt-get update && apt-get install -y nodejs npm && \
    rm -rf /var/lib/apt/lists/*

# Set the working directory
WORKDIR /app

# Copy requirements and install Python dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy the rest of the application code
COPY . .

# Run the agent
CMD ["python", "finance_monitor.py"]
```

## Step 2: Store Secrets in Secret Manager

Ensure you have the `gcloud` CLI installed and authenticated. Store your sensitive files and API keys as secrets so they aren't hardcoded into your Docker image.

```bash
# 1. Enable Secret Manager API
gcloud services enable secretmanager.googleapis.com

# 2. Store your Gemini API Key
printf "YOUR_GEMINI_API_KEY" | gcloud secrets create gemini-api-key --data-file=-

# 3. Store your OAuth files (Make sure token.json was generated locally first!)
gcloud secrets create agent-credentials --data-file=credentials.json
gcloud secrets create agent-token --data-file=token.json
```

## Step 3: Build and Push the Docker Image

We will use Google Artifact Registry to store the Docker image.

```bash
# 1. Enable APIs
gcloud services enable artifactregistry.googleapis.com cloudbuild.googleapis.com

# 2. Create a repository
gcloud artifacts repositories create agent-repo \
    --repository-format=docker \
    --location=us-central1

# 3. Build and push the image using Cloud Build
gcloud builds submit --tag us-central1-docker.pkg.dev/YOUR_PROJECT_ID/agent-repo/finance-agent
```

## Step 4: Create the Cloud Run Job

Now, create a Cloud Run Job that executes your container and securely mounts the secrets from Step 2 as files in the `/app` directory, matching the local environment.

```bash
# Enable Cloud Run API
gcloud services enable run.googleapis.com

# Create the Job
gcloud run jobs create finance-monitor-job \
    --image us-central1-docker.pkg.dev/YOUR_PROJECT_ID/agent-repo/finance-agent \
    --region us-central1 \
    --set-env-vars GEMINI_API_KEY=projects/YOUR_PROJECT_ID/secrets/gemini-api-key/versions/latest \
    --set-secrets /app/credentials.json=agent-credentials:latest \
    --set-secrets /app/token.json=agent-token:latest
```

## Step 5: Automate with Cloud Scheduler

Finally, set up a cron job to trigger this agent automatically. For example, to run it every day at 8:00 AM:

```bash
# Enable Cloud Scheduler API
gcloud services enable cloudscheduler.googleapis.com

# Create the trigger
gcloud scheduler jobs create http daily-finance-scan \
    --location us-central1 \
    --schedule "0 8 * * *" \
    --uri "[https://us-central1-run.googleapis.com/apis/run.googleapis.com/v1/namespaces/YOUR_PROJECT_ID/jobs/finance-monitor-job:run](https://us-central1-run.googleapis.com/apis/run.googleapis.com/v1/namespaces/YOUR_PROJECT_ID/jobs/finance-monitor-job:run)" \
    --http-method POST \
    --oauth-service-account-email YOUR_DEFAULT_COMPUTE_SERVICE_ACCOUNT@developer.gserviceaccount.com
```

### 🎉 Deployment Complete

Your Agentic Credit Card Finance Monitor is now running completely serverless! It will wake up every morning at 8:00 AM, read your emails, update your Google Sheets, perform its analytical reasoning, and quietly shut down—costing you practically nothing in Google Cloud compute fees.