#!/usr/bin/env bash
# Run this in Google Cloud Shell, inside the folder that has:
#   app.py parent_app.py logo.png requirements.txt Dockerfile
#   crm_secrets.toml parent_secrets.toml   (copy of your Streamlit "Secrets" text for each app)
set -euo pipefail

REGION="${REGION:-asia-southeast1}"   # domain mappings are NOT available in Mumbai (asia-south1)
PROJECT_ID="$(gcloud config get-value project)"
PROJECT_NUMBER="$(gcloud projects describe "$PROJECT_ID" --format='value(projectNumber)')"
RUN_SA="${PROJECT_NUMBER}-compute@developer.gserviceaccount.com"

echo "== 1. Enable APIs"
gcloud services enable run.googleapis.com cloudbuild.googleapis.com \
  artifactregistry.googleapis.com secretmanager.googleapis.com

echo "== 2. Store the secrets in Secret Manager"
for pair in "crm-secrets:crm_secrets.toml" "parent-secrets:parent_secrets.toml"; do
  name="${pair%%:*}"; file="${pair##*:}"
  [ -f "$file" ] || { echo "Missing file: $file"; exit 1; }
  if gcloud secrets describe "$name" >/dev/null 2>&1; then
    gcloud secrets versions add "$name" --data-file="$file"
  else
    gcloud secrets create "$name" --data-file="$file"
  fi
  gcloud secrets add-iam-policy-binding "$name" \
    --member="serviceAccount:${RUN_SA}" --role="roles/secretmanager.secretAccessor" >/dev/null
done

deploy() {  # name  app-file  secret  max-instances  memory
  gcloud run deploy "$1" --source . --region "$REGION" --allow-unauthenticated \
    --set-env-vars "APP_FILE=$2" \
    --set-secrets "/app/.streamlit/secrets.toml=$3:latest" \
    --session-affinity --timeout 3600 --max-instances "$4" --memory "$5" --cpu 1
}

echo "== 3. Deploy the two apps"
deploy aim-crm    app.py        crm-secrets    1 1Gi
deploy aim-parent parent_app.py parent-secrets 1 2Gi   # 1 instance: exam sessions live in memory

echo "== Done. Test URLs:"
gcloud run services list --region "$REGION" --format="table(metadata.name,status.url)"
echo "Next: delete the .toml files here ->  rm crm_secrets.toml parent_secrets.toml"
