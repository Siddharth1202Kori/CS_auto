"""
Seed script: populates DB with realistic simulated customers, orders, and tickets.
Run: python -m backend.seed
"""

import asyncio
import random
from datetime import datetime, timedelta, timezone

from faker import Faker

from backend.database import (
    AsyncSessionLocal,
    create_customer,
    create_order,
    create_ticket,
    get_customer_by_email,
    init_db,
    log_event,
)
from backend.models import DeliveryStatus, LoyaltyTier, TicketSource

fake = Faker()

TICKET_SCENARIOS = [
    # (message_template, source, priority_hint)
    ("Hi, I just wanted to know where my order #{order_id} is. Thanks!", "email", "Low"),
    ("What is your return policy for electronics?", "chat", "Low"),
    ("Do you ship internationally?", "api", "Low"),
    ("Can I change the delivery address for order #{order_id}?", "email", "Medium"),
    ("Order #{order_id} shows 'Delayed' — can you give me an update?", "email", "Medium"),
    ("I haven't received my package for order #{order_id} yet. It was supposed to arrive 3 days ago.", "email", "Medium"),
    ("I want to return order #{order_id}. The item was damaged when it arrived.", "email", "High"),
    ("I need a FULL REFUND for order #{order_id}. This is completely unacceptable. I've been a loyal customer for years!", "email", "High"),
    ("ORDER #{order_id} NEVER ARRIVED. I want my money back NOW or I'm filing a chargeback with my bank!", "email", "High"),
    ("I was charged TWICE for order #{order_id}. This looks like FRAUD. I will be contacting my lawyer if this isn't resolved immediately.", "email", "Escalated"),
    ("My account was compromised and someone placed order #{order_id} without my permission. I need this escalated to your security team NOW.", "email", "Escalated"),
    ("I am a VIP member and I expect priority service. My order #{order_id} is delayed and no one has contacted me. This is your last chance before I post a public review.", "email", "High"),
]


async def seed() -> None:
    await init_db()

    async with AsyncSessionLocal() as session:
        customers = []

        # Create 10 customers: mix of VIP and Standard
        customer_data = [
            ("Alice Monroe", "alice.monroe@example.com", LoyaltyTier.VIP),
            ("Bob Chen", "bob.chen@example.com", LoyaltyTier.VIP),
            ("Carol Smith", "carol.smith@example.com", LoyaltyTier.STANDARD),
            ("David Park", "david.park@example.com", LoyaltyTier.STANDARD),
            ("Eva Torres", "eva.torres@example.com", LoyaltyTier.VIP),
            ("Frank Lewis", "frank.lewis@example.com", LoyaltyTier.STANDARD),
            ("Grace Kim", "grace.kim@example.com", LoyaltyTier.STANDARD),
            ("Henry Patel", "henry.patel@example.com", LoyaltyTier.VIP),
            ("Isla Nguyen", "isla.nguyen@example.com", LoyaltyTier.STANDARD),
            ("James Wright", "james.wright@example.com", LoyaltyTier.STANDARD),
        ]

        for name, email, tier in customer_data:
            existing = await get_customer_by_email(session, email)
            if existing:
                customers.append(existing)
                continue
            customer = await create_customer(session, name=name, email=email, loyalty_tier=tier)
            customers.append(customer)

        print(f"Seeded {len(customers)} customers.")

        # Create 1-3 orders per customer
        all_orders = []
        product_catalog = [
            {"name": "Wireless Headphones", "sku": "WH-200"},
            {"name": "USB-C Hub", "sku": "UC-H5"},
            {"name": "Mechanical Keyboard", "sku": "MK-PRO"},
            {"name": "4K Webcam", "sku": "WC-4K"},
            {"name": "Laptop Stand", "sku": "LS-ALU"},
            {"name": "Smart Watch", "sku": "SW-X3"},
            {"name": "Portable SSD 1TB", "sku": "SSD-1T"},
            {"name": "Monitor Light Bar", "sku": "MLB-PRO"},
        ]

        statuses = list(DeliveryStatus)

        for customer in customers:
            num_orders = random.randint(1, 3)
            for _ in range(num_orders):
                num_items = random.randint(1, 3)
                cart = random.sample(product_catalog, num_items)
                items = [
                    {**p, "qty": random.randint(1, 2), "price": round(random.uniform(29.99, 299.99), 2)}
                    for p in cart
                ]
                total = round(sum(i["price"] * i["qty"] for i in items), 2)
                purchase_date = datetime.now(timezone.utc) - timedelta(days=random.randint(1, 30))
                status = random.choice(statuses)
                tracking = fake.bothify(text="TRK-########") if status != DeliveryStatus.PROCESSING else None

                order = await create_order(
                    session,
                    customer_id=customer.id,
                    items=items,
                    total_price=total,
                    purchase_date=purchase_date,
                    delivery_status=status,
                    tracking_number=tracking,
                )
                all_orders.append((customer, order))

        print(f"Seeded {len(all_orders)} orders.")

        # Create tickets — one per scenario, assigned to random customers + orders
        ticket_count = 0
        for scenario_msg, source, _ in TICKET_SCENARIOS:
            customer, order = random.choice(all_orders)
            message = scenario_msg.replace("{order_id}", str(order.id))

            ticket = await create_ticket(
                session,
                message=message,
                source=source,
                customer_id=customer.id,
            )
            await log_event(
                session,
                ticket_id=ticket.id,
                event_type="ticket_ingested",
                actor="system",
                payload={"source": source, "customer_email": customer.email},
            )
            ticket_count += 1

        # Add 5 anonymous tickets (no customer ID — simulates contact form)
        for _ in range(5):
            msg = random.choice([
                "Hi, I need help with my recent purchase.",
                "Can you help me track an order?",
                "I want to cancel my order, what should I do?",
                "Your website is not letting me complete checkout.",
                "I have a question about your warranty policy.",
            ])
            ticket = await create_ticket(session, message=msg, source="chat", customer_id=None)
            await log_event(
                session,
                ticket_id=ticket.id,
                event_type="ticket_ingested",
                actor="system",
                payload={"source": "chat", "customer_email": None},
            )
            ticket_count += 1

        print(f"Seeded {ticket_count} tickets.")
        print("Stage 1 seed complete.")


if __name__ == "__main__":
    asyncio.run(seed())
