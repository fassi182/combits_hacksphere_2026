from typing import Optional

from fastapi import APIRouter, Depends, Query, status

from app.database.repositories import ConflictError, StoreRepository
from app.models.schemas import (
    CustomerCreditUpdateRequest,
    OwnerApprovalCreate,
    OwnerApprovalResolve,
    ProcessingLogCreate,
    TransactionCreate,
)
from app.routes.deps import get_repository, handle_domain_errors
from app.services.export_service import format_whatsapp_confirmation
from app.services.notification_service import send_notification

router = APIRouter(prefix="/api/v1", tags=["Approvals, Logs & Transactions"])


@router.get("/approvals")
@handle_domain_errors
def list_approvals(
    approval_status: Optional[str] = Query(default=None, alias="status"),
    store_id: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    repo: StoreRepository = Depends(get_repository),
):
    approvals = repo.list_owner_approvals(
        status=approval_status, store_id=store_id, limit=limit
    )
    return {"status": "success", "count": len(approvals), "approvals": approvals}


@router.post("/approvals", status_code=status.HTTP_201_CREATED)
@handle_domain_errors
def create_approval(
    payload: OwnerApprovalCreate,
    repo: StoreRepository = Depends(get_repository),
):
    approval = repo.create_owner_approval(payload)
    return {"status": "success", "approval": approval}


@router.patch("/approvals/{approval_id}")
@handle_domain_errors
def resolve_approval(
    approval_id: str,
    payload: OwnerApprovalResolve,
    repo: StoreRepository = Depends(get_repository),
):
    approval = repo.resolve_owner_approval(approval_id, payload)
    updated_order = None
    order_id = approval.get("order_id")
    risk_type = approval.get("risk_type")

    if order_id and risk_type in ("high_value_credit_new_number", "credit_limit_exceeded"):
        if payload.status == "approved":
            try:
                updated_order = repo.confirm_order_and_deduct_stock(order_id)
            except ConflictError:
                updated_order = repo.get_order_by_id(order_id)
            if float(approval.get("requested_amount", 0)) > 0 and approval.get("customer_id"):
                repo.update_customer_credit(
                    approval["customer_id"],
                    CustomerCreditUpdateRequest(
                        amount=float(approval["requested_amount"]),
                        transaction_type="credit",
                        payment_method="credit",
                        description=f"Owner-approved credit order {order_id}",
                        order_id=order_id,
                        allow_limit_override=True,
                    ),
                )
        elif payload.status == "rejected":
            updated_order = repo.update_order_status(order_id, "cancelled")

    if updated_order and updated_order.get("customer_phone"):
        msg = (
            format_whatsapp_confirmation(updated_order)
            if payload.status == "approved"
            else f"Order {order_id} was not approved by store owner: {payload.owner_decision}"
        )
        send_notification(
            database=repo.db,
            recipient_phone=updated_order["customer_phone"],
            body=msg,
            message_type="owner_decision",
            order_id=order_id,
            store_id=updated_order.get("store_id"),
        )

    return {"status": "success", "approval": approval, "order": updated_order}


@router.get("/logs")
@handle_domain_errors
def list_logs(
    order_id: Optional[str] = Query(default=None),
    customer_id: Optional[str] = Query(default=None),
    log_status: Optional[str] = Query(default=None, alias="status"),
    store_id: Optional[str] = Query(default=None),
    input_type: Optional[str] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    repo: StoreRepository = Depends(get_repository),
):
    logs = repo.list_processing_logs(
        order_id=order_id,
        customer_id=customer_id,
        status=log_status,
        store_id=store_id,
        input_type=input_type,
        limit=limit,
    )
    return {"status": "success", "count": len(logs), "logs": logs}


@router.get("/logs/summary")
@handle_domain_errors
def get_logs_summary(
    store_id: Optional[str] = Query(default=None),
    repo: StoreRepository = Depends(get_repository),
):
    summary = repo.get_trace_summary(store_id=store_id)
    return {"status": "success", "trace_summary": summary}


@router.post("/logs", status_code=status.HTTP_201_CREATED)
@handle_domain_errors
def create_log(
    payload: ProcessingLogCreate,
    repo: StoreRepository = Depends(get_repository),
):
    log = repo.create_processing_log(payload)
    return {"status": "success", "log": log}


@router.get("/transactions")
@handle_domain_errors
def list_transactions(
    customer_id: Optional[str] = Query(default=None),
    order_id: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    repo: StoreRepository = Depends(get_repository),
):
    transactions = repo.list_transactions(
        customer_id=customer_id, order_id=order_id, limit=limit
    )
    return {
        "status": "success",
        "count": len(transactions),
        "transactions": transactions,
    }


@router.post("/transactions", status_code=status.HTTP_201_CREATED)
@handle_domain_errors
def create_transaction(
    payload: TransactionCreate,
    repo: StoreRepository = Depends(get_repository),
):
    tx = repo.create_transaction(payload)
    return {"status": "success", "transaction": tx}
