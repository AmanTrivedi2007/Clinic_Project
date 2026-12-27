
from datetime import time
from pathlib import Path

from fastapi import FastAPI, HTTPException, status
from pydantic import BaseModel, Field, ConfigDict, model_validator
from pwdlib import PasswordHash

from database import supabase, test_connection


# --------------------------------------------------
# 1. Application configuration
# --------------------------------------------------

app = FastAPI(
    title="Clinic Admin Dashboard API",
    description="Backend APIs for clinic administration",
    version="1.0.0"
)

password_hasher = PasswordHash.recommended()


# --------------------------------------------------
# 2. Clinic registration request model
# --------------------------------------------------

class ClinicRegistration(BaseModel):

    model_config = ConfigDict(str_strip_whitespace=True)

    clinic_name: str = Field(
        min_length=2,
        max_length=150
    )

    opening_time: time

    closing_time: time

    slot_duration: int = Field(
        gt=0,
        le=1440
    )

    clinic_mobile: str = Field(
        pattern=r"^\+?[0-9]{10,15}$"
    )

    clinic_registration_number: str = Field(
        min_length=3,
        max_length=100
    )

    doctor_name: str = Field(
        min_length=2,
        max_length=150
    )

    password: str = Field(
        min_length=8
    )

    confirm_password: str

    # Validate related fields
    @model_validator(mode="after")
    def validate_clinic(self):

        if self.closing_time <= self.opening_time:
            raise ValueError(
                "Closing time must be after opening time"
            )

        if self.password != self.confirm_password:
            raise ValueError(
                "Password and confirm password do not match"
            )

        return self

class ClinicStatusUpdate(BaseModel):
    is_enabled: bool
# --------------------------------------------------
# 3. Register clinic endpoint
# --------------------------------------------------

@app.post(
    "/admin/register-clinic",
    status_code=status.HTTP_201_CREATED
)
def register_clinic(request: ClinicRegistration):

    try:

        registration_number = (
            request.clinic_registration_number.upper()
        )

        # Check if registration number already exists
        existing_clinic = (
            supabase
            .table("clinic")
            .select("id")
            .eq(
                "clinic_registration_number",
                registration_number
            )
            .limit(1)
            .execute()
        )

        if existing_clinic.data:

            raise HTTPException(
                status_code=409,
                detail="Clinic registration number already exists"
            )

        # Hash password
        hashed_password = password_hasher.hash(
            request.password
        )

        # Prepare clinic information
        clinic_data = {

            "clinic_name": request.clinic_name,

            "opening_time": request.opening_time.isoformat(),

            "closing_time": request.closing_time.isoformat(),

            "slot_duration_minutes": request.slot_duration,

            "clinic_mobile": request.clinic_mobile,

            "clinic_registration_number": registration_number,

            "doctor_name": request.doctor_name,

            "password_hash": hashed_password
        }

        # Insert clinic into PostgreSQL
        result = (
            supabase
            .table("clinic")
            .insert(clinic_data)
            .execute()
        )

        if not result.data:

            raise HTTPException(
                status_code=500,
                detail="Clinic registration failed"
            )

        saved_clinic = result.data[0]

        # Return clinic information
        # Never return the password or password hash

        return {

            "message": "Clinic registered successfully",

            "clinic": {

                "id": saved_clinic["id"],

                "clinic_name": saved_clinic["clinic_name"],

                "clinic_registration_number":
                    saved_clinic["clinic_registration_number"],

                "doctor_name": saved_clinic["doctor_name"],

                "clinic_mobile": saved_clinic["clinic_mobile"],

                "opening_time": saved_clinic["opening_time"],

                "closing_time": saved_clinic["closing_time"],

                "slot_duration_minutes":
                    saved_clinic["slot_duration_minutes"]
            }
        }

    except HTTPException:
        raise

    except Exception as error:

        print("Clinic registration error:", error)

        # Handle a duplicate registration number
        if (
            getattr(error, "code", None) == "23505"
            or "duplicate key" in str(error).lower()
        ):
            raise HTTPException(
                status_code=409,
                detail="Clinic registration number already exists"
            )

        raise HTTPException(
            status_code=500,
            detail="Something went wrong while registering clinic"
        )


# --------------------------------------------------
# 4. Database connection test
# --------------------------------------------------

@app.get("/admin/test-database")
def database_status():

    result = test_connection()

    if not result["connected"]:

        raise HTTPException(
            status_code=503,
            detail=result["message"]
        )

    return result


@app.patch("/admin/clinics/{clinic_id}/status")
def update_clinic_status(
    clinic_id: str,
    request: ClinicStatusUpdate
):
    try:
        # Update the clinic status in Supabase
        result = (
            supabase.table("clinic")
            .update({"is_enabled": request.is_enabled})
            .eq("id", clinic_id)
            .select("id, clinic_name, is_enabled")
            .execute()
        )

        # Check whether the clinic exists
        if not result.data:
            raise HTTPException(
                status_code=404,
                detail="Clinic not found"
            )

        clinic = result.data[0]

        return {
            "message": (
                "Clinic enabled successfully"
                if clinic["is_enabled"]
                else "Clinic disabled successfully"
            ),
            "clinic": clinic
        }

    except HTTPException:
        raise

    except Exception as error:
        print("Clinic status update error:", error)
        raise HTTPException(
            status_code=500,
            detail="Unable to update clinic status"
        )

@app.get("/")
def home():

    return {
        "message": "Clinic Admin Dashboard API is running"
    }
