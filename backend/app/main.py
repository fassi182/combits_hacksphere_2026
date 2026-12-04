
from app.database.mongodb import db, test_connection
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from app.services.gemini import generate_ai_response
from pydantic import BaseModel

app = FastAPI(
    title="Hackathon Integration API",
    description="Backend for Expo, AI and MongoDB integration",
    version="1.0.0"
)

# Allow local Expo frontend and deployed Firebase frontend
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:8081",
        "http://127.0.0.1:8081",
        "https://combits-hacksphere-2026.web.app",
        "https://combits-hacksphere-2026.firebaseapp.com",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/")
async def root():
    return {
        "message": "Hackathon API is running",
        "status": "success"
    }


@app.get("/health")
async def health():
    return {
        "status": "healthy",
        "service": "backend"
    }


@app.get("/api/v1/test")
async def test_api():
    return {
        "message": "Frontend and backend integration is ready",
        "status": "success"
    }


@app.get("/api/v1/db-test")
def database_test():
    try:
        test_connection()

        result = db.connection_tests.insert_one({
            "message": "MongoDB connection successful",
            "project": "hackathon_integration"
        })

        return {
            "status": "success",
            "database": db.name,
            "message": "MongoDB connected and document inserted",
            "document_id": str(result.inserted_id)
        }

    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Database connection failed: {str(e)}"
        )


class MessageRequest(BaseModel):
    message: str


@app.post("/api/v1/message")
def receive_message(data: MessageRequest):
    try:
        ai_reply = generate_ai_response(data.message)

        return {
            "status": "success",
            "received_message": data.message,
            "reply": ai_reply
        }

    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"AI generation failed: {str(e)}"
        )
