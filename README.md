# AI Photo Editor MVP

Minimal web-based AI photo editor MVP:

- upload one image
- enter one edit instruction
- call OpenAI image edit API
- return and display one edited image

## Stack

- Backend: FastAPI
- Frontend: static HTML/CSS/JS served by FastAPI
- Model: OpenAI `gpt-image-1.5`

This keeps the first version runnable on the current machine without requiring Node.js. Once the loop is stable, the frontend can be split into a separate Next.js app.

## Quick start

1. Create and activate a virtual environment.
2. Install dependencies:

```powershell
pip install -r requirements.txt
```

3. Set your API key:

```powershell
$env:OPENAI_API_KEY="your_api_key"
```

4. Start the server:

```powershell
uvicorn app.main:app --reload
```

5. Open:

`http://127.0.0.1:8000`

## Notes

- The app stores uploaded files in `app/uploads/`.
- Generated files are stored in `app/outputs/`.
- If your account is not enabled for GPT Image, the API will return an upstream error.
