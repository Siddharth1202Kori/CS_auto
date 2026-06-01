from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import selectinload

from backend.config import settings
from backend.models import (
    AuditLog,
    Base,
    Customer,
    Order,
    Ticket,
    TicketStatus,
)

engine = create_async_engine(settings.database_url, echo=False)
AsyncSessionLocal = async_sessionmaker(engine, expire_on_commit=False)


async def init_db() -> None:
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


async def get_session() -> AsyncSession:
    async with AsyncSessionLocal() as session:
        yield session


# ---------- Customer CRUD ----------

async def create_customer(session: AsyncSession, name: str, email: str, loyalty_tier: str) -> Customer:
    customer = Customer(name=name, email=email, loyalty_tier=loyalty_tier)
    session.add(customer)
    await session.commit()
    await session.refresh(customer)
    return customer


async def get_customer_by_email(session: AsyncSession, email: str) -> Customer | None:
    result = await session.execute(select(Customer).where(Customer.email == email))
    return result.scalar_one_or_none()


async def get_customer_by_id(session: AsyncSession, customer_id: int) -> Customer | None:
    result = await session.execute(
        select(Customer)
        .where(Customer.id == customer_id)
        .options(selectinload(Customer.orders))
    )
    return result.scalar_one_or_none()


async def list_customers(session: AsyncSession) -> list[Customer]:
    result = await session.execute(select(Customer))
    return list(result.scalars().all())


# ---------- Order CRUD ----------

async def create_order(
    session: AsyncSession,
    customer_id: int,
    items: dict,
    total_price: float,
    purchase_date,
    delivery_status: str,
    tracking_number: str | None = None,
) -> Order:
    order = Order(
        customer_id=customer_id,
        items=items,
        total_price=total_price,
        purchase_date=purchase_date,
        delivery_status=delivery_status,
        tracking_number=tracking_number,
    )
    session.add(order)
    await session.commit()
    await session.refresh(order)
    return order


async def get_orders_for_customer(session: AsyncSession, customer_id: int) -> list[Order]:
    result = await session.execute(
        select(Order).where(Order.customer_id == customer_id).order_by(Order.purchase_date.desc())
    )
    return list(result.scalars().all())


# ---------- Ticket CRUD ----------

async def create_ticket(
    session: AsyncSession,
    message: str,
    source: str = "email",
    customer_id: int | None = None,
) -> Ticket:
    ticket = Ticket(message=message, source=source, customer_id=customer_id)
    session.add(ticket)
    await session.commit()
    await session.refresh(ticket)
    return ticket


async def get_ticket_by_id(session: AsyncSession, ticket_id: int) -> Ticket | None:
    result = await session.execute(
        select(Ticket)
        .where(Ticket.id == ticket_id)
        .options(selectinload(Ticket.audit_logs), selectinload(Ticket.customer))
    )
    return result.scalar_one_or_none()


async def get_new_tickets(session: AsyncSession, limit: int = 50) -> list[Ticket]:
    result = await session.execute(
        select(Ticket)
        .where(Ticket.status == TicketStatus.NEW)
        .order_by(Ticket.created_at.asc())
        .limit(limit)
    )
    return list(result.scalars().all())


async def get_pending_review_tickets(session: AsyncSession) -> list[Ticket]:
    result = await session.execute(
        select(Ticket)
        .where(Ticket.status == TicketStatus.PENDING_REVIEW)
        .options(selectinload(Ticket.customer))
        .order_by(Ticket.created_at.asc())
    )
    return list(result.scalars().all())


async def list_tickets(
    session: AsyncSession,
    status: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[Ticket]:
    q = select(Ticket).options(selectinload(Ticket.customer))
    if status:
        q = q.where(Ticket.status == status)
    q = q.order_by(Ticket.created_at.desc()).limit(limit).offset(offset)
    result = await session.execute(q)
    return list(result.scalars().all())


async def update_ticket(session: AsyncSession, ticket_id: int, **kwargs) -> Ticket | None:
    await session.execute(
        update(Ticket).where(Ticket.id == ticket_id).values(**kwargs)
    )
    await session.commit()
    return await get_ticket_by_id(session, ticket_id)


# ---------- AuditLog CRUD ----------

async def log_event(
    session: AsyncSession,
    ticket_id: int,
    event_type: str,
    actor: str = "system",
    payload: dict | None = None,
) -> AuditLog:
    entry = AuditLog(
        ticket_id=ticket_id,
        event_type=event_type,
        actor=actor,
        payload=payload,
    )
    session.add(entry)
    await session.commit()
    await session.refresh(entry)
    return entry


async def get_audit_logs(
    session: AsyncSession,
    ticket_id: int | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[AuditLog]:
    q = select(AuditLog)
    if ticket_id:
        q = q.where(AuditLog.ticket_id == ticket_id)
    q = q.order_by(AuditLog.created_at.desc()).limit(limit).offset(offset)
    result = await session.execute(q)
    return list(result.scalars().all())
