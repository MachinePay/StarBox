from fastapi import FastAPI, APIRouter, HTTPException, Depends, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from fastapi.responses import StreamingResponse
from dotenv import load_dotenv
from starlette.middleware.cors import CORSMiddleware
from motor.motor_asyncio import AsyncIOMotorClient
import os
import logging
from pathlib import Path
from pydantic import BaseModel, Field, ConfigDict, EmailStr
from typing import List, Optional
import uuid
from datetime import datetime, timezone, timedelta
import jwt
from passlib.context import CryptContext
from reportlab.lib.pagesizes import letter
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
from openpyxl import Workbook
from io import BytesIO


ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / '.env')

# MongoDB connection
mongo_url = os.environ['MONGO_URL']
client = AsyncIOMotorClient(mongo_url)
db = client[os.environ['DB_NAME']]

# Security
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
security = HTTPBearer()
SECRET_KEY = os.environ.get('JWT_SECRET_KEY', 'starbox-secret-key-change-in-production')
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_DAYS = 30

# Create the main app without a prefix
app = FastAPI()

# Create a router with the /api prefix
api_router = APIRouter(prefix="/api")


# Models
class UserRole(BaseModel):
    ADMIN: str = "admin"
    EMPLOYEE: str = "employee"

class User(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    name: str
    email: EmailStr
    role: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

class UserCreate(BaseModel):
    name: str
    email: EmailStr
    password: str
    role: str

class UserLogin(BaseModel):
    email: EmailStr
    password: str

class Token(BaseModel):
    access_token: str
    token_type: str
    user: User

class Category(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    name: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

class CategoryCreate(BaseModel):
    name: str

class Bill(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    due_date: str
    city: str
    account: str
    category: str
    observations: str
    bill_type: str
    status: str = "open"
    paid_date: Optional[str] = None
    amount: float
    created_by: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

class BillCreate(BaseModel):
    due_date: str
    city: str
    account: str
    category: str
    observations: str
    bill_type: str
    amount: float

class BillUpdate(BaseModel):
    due_date: Optional[str] = None
    city: Optional[str] = None
    account: Optional[str] = None
    category: Optional[str] = None
    observations: Optional[str] = None
    bill_type: Optional[str] = None
    amount: Optional[float] = None

class BillStatusUpdate(BaseModel):
    status: str

class DashboardReport(BaseModel):
    total_paid: float
    total_open: float
    bills_by_category: List[dict]
    bills_by_date: List[dict]
    upcoming_bills: int
    overdue_bills: int

class AlertItem(BaseModel):
    id: str
    account: str
    due_date: str
    amount: float
    city: str
    category: str
    days_until_due: int
    urgency: str


# Helper functions
def verify_password(plain_password, hashed_password):
    return pwd_context.verify(plain_password, hashed_password)

def get_password_hash(password):
    return pwd_context.hash(password)

def create_access_token(data: dict):
    to_encode = data.copy()
    expire = datetime.now(timezone.utc) + timedelta(days=ACCESS_TOKEN_EXPIRE_DAYS)
    to_encode.update({"exp": expire})
    encoded_jwt = jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)
    return encoded_jwt

async def get_current_user(credentials: HTTPAuthorizationCredentials = Depends(security)):
    try:
        token = credentials.credentials
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        user_id: str = payload.get("sub")
        if user_id is None:
            raise HTTPException(status_code=401, detail="Invalid authentication credentials")
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Token expired")
    except jwt.JWTError:
        raise HTTPException(status_code=401, detail="Could not validate credentials")
    except Exception:
        raise HTTPException(status_code=401, detail="Authentication failed")
    
    user = await db.users.find_one({"id": user_id}, {"_id": 0})
    if user is None:
        raise HTTPException(status_code=401, detail="User not found")
    
    if isinstance(user['created_at'], str):
        user['created_at'] = datetime.fromisoformat(user['created_at'])
    
    return User(**user)

async def get_admin_user(current_user: User = Depends(get_current_user)):
    if current_user.role != "admin":
        raise HTTPException(status_code=403, detail="Access denied. Admin only.")
    return current_user


# Auth Routes
@api_router.post("/auth/register", response_model=Token)
async def register(user_input: UserCreate):
    # Check if user exists
    existing_user = await db.users.find_one({"email": user_input.email}, {"_id": 0})
    if existing_user:
        raise HTTPException(status_code=400, detail="Email already registered")
    
    # Create user
    user_dict = user_input.model_dump(exclude={'password'})
    user_obj = User(**user_dict)
    
    doc = user_obj.model_dump()
    doc['created_at'] = doc['created_at'].isoformat()
    doc['password'] = get_password_hash(user_input.password)
    
    await db.users.insert_one(doc)
    
    # Create token
    access_token = create_access_token(data={"sub": user_obj.id})
    
    return Token(access_token=access_token, token_type="bearer", user=user_obj)

@api_router.post("/auth/login", response_model=Token)
async def login(user_input: UserLogin):
    user = await db.users.find_one({"email": user_input.email}, {"_id": 0})
    if not user or not verify_password(user_input.password, user['password']):
        raise HTTPException(status_code=401, detail="Invalid email or password")
    
    if isinstance(user['created_at'], str):
        user['created_at'] = datetime.fromisoformat(user['created_at'])
    
    user_obj = User(**{k: v for k, v in user.items() if k != 'password'})
    access_token = create_access_token(data={"sub": user_obj.id})
    
    return Token(access_token=access_token, token_type="bearer", user=user_obj)

@api_router.get("/auth/me", response_model=User)
async def get_me(current_user: User = Depends(get_current_user)):
    return current_user


# Category Routes
@api_router.get("/categories", response_model=List[Category])
async def get_categories(current_user: User = Depends(get_current_user)):
    categories = await db.categories.find({}, {"_id": 0}).to_list(1000)
    for cat in categories:
        if isinstance(cat['created_at'], str):
            cat['created_at'] = datetime.fromisoformat(cat['created_at'])
    return categories

@api_router.post("/categories", response_model=Category)
async def create_category(category_input: CategoryCreate, current_user: User = Depends(get_current_user)):
    # Check if category exists
    existing = await db.categories.find_one({"name": category_input.name}, {"_id": 0})
    if existing:
        if isinstance(existing['created_at'], str):
            existing['created_at'] = datetime.fromisoformat(existing['created_at'])
        return Category(**existing)
    
    category_obj = Category(**category_input.model_dump())
    doc = category_obj.model_dump()
    doc['created_at'] = doc['created_at'].isoformat()
    
    await db.categories.insert_one(doc)
    return category_obj


# Bill Routes
@api_router.get("/bills", response_model=List[Bill])
async def get_bills(
    bill_type: Optional[str] = None,
    status: Optional[str] = None,
    category: Optional[str] = None,
    city: Optional[str] = None,
    current_user: User = Depends(get_current_user)
):
    query = {}
    if bill_type:
        query['bill_type'] = bill_type
    if status:
        query['status'] = status
    if category:
        query['category'] = category
    if city:
        query['city'] = city
    
    bills = await db.bills.find(query, {"_id": 0}).sort("due_date", 1).to_list(10000)
    for bill in bills:
        if isinstance(bill['created_at'], str):
            bill['created_at'] = datetime.fromisoformat(bill['created_at'])
        if isinstance(bill['updated_at'], str):
            bill['updated_at'] = datetime.fromisoformat(bill['updated_at'])
    return bills

@api_router.post("/bills", response_model=Bill)
async def create_bill(bill_input: BillCreate, current_user: User = Depends(get_current_user)):
    bill_dict = bill_input.model_dump()
    bill_dict['created_by'] = current_user.id
    bill_obj = Bill(**bill_dict)
    
    doc = bill_obj.model_dump()
    doc['created_at'] = doc['created_at'].isoformat()
    doc['updated_at'] = doc['updated_at'].isoformat()
    
    await db.bills.insert_one(doc)
    return bill_obj

@api_router.put("/bills/{bill_id}", response_model=Bill)
async def update_bill(
    bill_id: str,
    bill_input: BillUpdate,
    current_user: User = Depends(get_current_user)
):
    bill = await db.bills.find_one({"id": bill_id}, {"_id": 0})
    if not bill:
        raise HTTPException(status_code=404, detail="Bill not found")
    
    update_data = {k: v for k, v in bill_input.model_dump().items() if v is not None}
    update_data['updated_at'] = datetime.now(timezone.utc).isoformat()
    
    await db.bills.update_one({"id": bill_id}, {"$set": update_data})
    
    updated_bill = await db.bills.find_one({"id": bill_id}, {"_id": 0})
    if isinstance(updated_bill['created_at'], str):
        updated_bill['created_at'] = datetime.fromisoformat(updated_bill['created_at'])
    if isinstance(updated_bill['updated_at'], str):
        updated_bill['updated_at'] = datetime.fromisoformat(updated_bill['updated_at'])
    
    return Bill(**updated_bill)

@api_router.patch("/bills/{bill_id}/status", response_model=Bill)
async def update_bill_status(
    bill_id: str,
    status_input: BillStatusUpdate,
    current_user: User = Depends(get_current_user)
):
    bill = await db.bills.find_one({"id": bill_id}, {"_id": 0})
    if not bill:
        raise HTTPException(status_code=404, detail="Bill not found")
    
    update_data = {
        'status': status_input.status,
        'updated_at': datetime.now(timezone.utc).isoformat()
    }
    
    if status_input.status == "paid":
        update_data['paid_date'] = datetime.now(timezone.utc).strftime('%Y-%m-%d')
    else:
        update_data['paid_date'] = None
    
    await db.bills.update_one({"id": bill_id}, {"$set": update_data})
    
    updated_bill = await db.bills.find_one({"id": bill_id}, {"_id": 0})
    if isinstance(updated_bill['created_at'], str):
        updated_bill['created_at'] = datetime.fromisoformat(updated_bill['created_at'])
    if isinstance(updated_bill['updated_at'], str):
        updated_bill['updated_at'] = datetime.fromisoformat(updated_bill['updated_at'])
    
    return Bill(**updated_bill)

@api_router.delete("/bills/{bill_id}")
async def delete_bill(bill_id: str, current_user: User = Depends(get_current_user)):
    result = await db.bills.delete_one({"id": bill_id})
    if result.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Bill not found")
    return {"message": "Bill deleted successfully"}


# Reports Routes
@api_router.get("/reports/dashboard", response_model=DashboardReport)
async def get_dashboard_report(current_user: User = Depends(get_admin_user)):
    all_bills = await db.bills.find({}, {"_id": 0}).to_list(10000)
    
    total_paid = sum(bill['amount'] for bill in all_bills if bill['status'] == 'paid')
    total_open = sum(bill['amount'] for bill in all_bills if bill['status'] == 'open')
    
    # Bills by category
    category_totals = {}
    for bill in all_bills:
        if bill['status'] == 'paid':
            cat = bill['category']
            category_totals[cat] = category_totals.get(cat, 0) + bill['amount']
    
    bills_by_category = [{"category": k, "total": v} for k, v in category_totals.items()]
    
    # Bills by date
    date_counts = {}
    for bill in all_bills:
        if bill['status'] == 'paid' and bill.get('paid_date'):
            date = bill['paid_date']
            date_counts[date] = date_counts.get(date, 0) + 1
    
    bills_by_date = [{"date": k, "count": v} for k, v in sorted(date_counts.items(), key=lambda x: x[1], reverse=True)[:10]]
    
    # Upcoming and overdue
    today = datetime.now(timezone.utc).date()
    upcoming_bills = 0
    overdue_bills = 0
    
    for bill in all_bills:
        if bill['status'] == 'open':
            due_date = datetime.strptime(bill['due_date'], '%Y-%m-%d').date()
            if due_date < today:
                overdue_bills += 1
            elif (due_date - today).days <= 7:
                upcoming_bills += 1
    
    return DashboardReport(
        total_paid=total_paid,
        total_open=total_open,
        bills_by_category=bills_by_category,
        bills_by_date=bills_by_date,
        upcoming_bills=upcoming_bills,
        overdue_bills=overdue_bills
    )

@api_router.get("/reports/alerts", response_model=List[AlertItem])
async def get_alerts(current_user: User = Depends(get_current_user)):
    open_bills = await db.bills.find({"status": "open"}, {"_id": 0}).to_list(10000)
    
    today = datetime.now(timezone.utc).date()
    alerts = []
    
    for bill in open_bills:
        due_date = datetime.strptime(bill['due_date'], '%Y-%m-%d').date()
        days_until = (due_date - today).days
        
        if days_until <= 1:
            urgency = "red"
        elif days_until <= 3:
            urgency = "yellow"
        else:
            urgency = "green"
        
        alerts.append(AlertItem(
            id=bill['id'],
            account=bill['account'],
            due_date=bill['due_date'],
            amount=bill['amount'],
            city=bill['city'],
            category=bill['category'],
            days_until_due=days_until,
            urgency=urgency
        ))
    
    # Sort by urgency and days
    urgency_order = {"red": 0, "yellow": 1, "green": 2}
    alerts.sort(key=lambda x: (urgency_order[x.urgency], x.days_until_due))
    
    return alerts

@api_router.get("/reports/export")
async def export_report(
    format: str = "pdf",
    current_user: User = Depends(get_admin_user)
):
    bills = await db.bills.find({}, {"_id": 0}).to_list(10000)
    
    if format == "pdf":
        buffer = BytesIO()
        doc = SimpleDocTemplate(buffer, pagesize=letter)
        elements = []
        styles = getSampleStyleSheet()
        
        # Title
        title = Paragraph("<b>Star Box - Relatório de Contas</b>", styles['Title'])
        elements.append(title)
        elements.append(Spacer(1, 20))
        
        # Table
        data = [['Conta', 'Vencimento', 'Valor', 'Status', 'Tipo', 'Categoria']]
        for bill in bills:
            data.append([
                bill['account'],
                bill['due_date'],
                f"R$ {bill['amount']:.2f}",
                bill['status'],
                bill['bill_type'],
                bill['category']
            ])
        
        table = Table(data)
        table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), colors.grey),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
            ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
            ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
            ('FONTSIZE', (0, 0), (-1, 0), 10),
            ('BOTTOMPADDING', (0, 0), (-1, 0), 12),
            ('BACKGROUND', (0, 1), (-1, -1), colors.beige),
            ('GRID', (0, 0), (-1, -1), 1, colors.black)
        ]))
        
        elements.append(table)
        doc.build(elements)
        buffer.seek(0)
        
        return StreamingResponse(
            buffer,
            media_type="application/pdf",
            headers={"Content-Disposition": "attachment; filename=relatorio_contas.pdf"}
        )
    
    elif format == "excel":
        wb = Workbook()
        ws = wb.active
        ws.title = "Contas"
        
        # Headers
        headers = ['Conta', 'Vencimento', 'Valor', 'Status', 'Tipo', 'Categoria', 'Cidade', 'Observações']
        ws.append(headers)
        
        # Data
        for bill in bills:
            ws.append([
                bill['account'],
                bill['due_date'],
                bill['amount'],
                bill['status'],
                bill['bill_type'],
                bill['category'],
                bill['city'],
                bill['observations']
            ])
        
        buffer = BytesIO()
        wb.save(buffer)
        buffer.seek(0)
        
        return StreamingResponse(
            buffer,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": "attachment; filename=relatorio_contas.xlsx"}
        )
    
    else:
        raise HTTPException(status_code=400, detail="Invalid format. Use 'pdf' or 'excel'")


# Include the router in the main app
app.include_router(api_router)

app.add_middleware(
    CORSMiddleware,
    allow_credentials=True,
    allow_origins=os.environ.get('CORS_ORIGINS', '*').split(','),
    allow_methods=["*"],
    allow_headers=["*"],
)

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

@app.on_event("shutdown")
async def shutdown_db_client():
    client.close()
