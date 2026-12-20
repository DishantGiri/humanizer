# Writing tools

The Next.js dashboard talks to FastAPI. Keep provider credentials on the backend. Set `NEXT_PUBLIC_API_URL` to the backend origin before building the frontend. For local development, use `http://localhost:8000`.

## Local setup

Run these commands from the backend directory with Python 3.12 and a virtual environment. Configure the model providers and a dedicated development database in `.env` first. Startup initializes the database, including the `writing_profiles` table.

```sh
python -m pip install -r requirements.txt
python similarity.py
python -m uvicorn app:app --host 127.0.0.1 --port 8000
```

The second command downloads the English MiniLM embedding model once. Use the same `FASTEMBED_CACHE_PATH` for setup and serving if you choose a custom location. The Dockerfile includes this download. Requests only load cached model files. When embeddings are unavailable, the report labels word overlap separately and leaves semantic similarity unavailable.

## Editing and privacy

- The dashboard’s **Write Like Me** tool accepts up to five files or pasted samples, with at least 40 words in total and at most 20,000 characters per sample. Saving a new profile replaces the account’s previous one. The profile contains measurements and counts from a fixed vocabulary. The uploaded passages are neither saved in that table nor sent to a model by this workflow.
- The editor sends the current draft, preferences and any selected profile measurements to a configured model provider. The separate API option `writing_samples` passes inline samples to the model. Rewrites using either kind of personalization skip the shared cache.
- Saved profiles belong to individual accounts. Deleting a profile removes the stored measurements. Signed-in rewrite history is separate and may contain the original and the edited text.
- Grammar and AI checks run locally without spending a rewrite. Both use English rules. A detector result describes patterns and cannot establish authorship. Review important facts even when consistency and similarity checks pass.
- The target word count is approximate. Protected keywords must match the original capitalization. The editor can retain the original when a draft fails checks.

## Verification

Run `python -m pytest -q` with pytest installed and an isolated test database. The tests create records and exercise the authenticated routes. Keep both project CSV fixtures at the repository root. Run `npm run build` from the frontend directory to verify the web app.
