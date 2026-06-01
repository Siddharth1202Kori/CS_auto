"""
Quick smoke test for Stage 2 classifier.
Run: python -m backend.test_stage2
Requires GROQ_API_KEY set in .env
"""

import asyncio

from backend.database import AsyncSessionLocal, get_new_tickets, init_db
from backend.graph import process_ticket

TEST_CASES = [
    ("What is your return policy for electronics?", "Low"),
    ("My order #42 shows Delayed. Can you update me?", "Medium"),
    ("I need a FULL REFUND. The item arrived broken and this is unacceptable!", "High"),
    ("I was charged twice and I'm contacting my lawyer if this isn't fixed NOW.", "Escalated"),
]


async def run():
    await init_db()

    print("=== Stage 2 Classifier Smoke Test ===\n")

    # Test with hardcoded messages
    for msg, expected in TEST_CASES:
        print(f"MSG: {msg[:70]}")
        print(f"EXPECTED: {expected}")

        # Use ticket_id=0 as dummy (no DB row) — just testing classifier parse
        from backend.schemas import TicketState, ClassificationResult
        from backend.graph import _classifier_llm, _CLASSIFIER_PROMPT, _parse_classification

        prompt = _CLASSIFIER_PROMPT.format(message=msg)
        response = await _classifier_llm.ainvoke(prompt)
        raw = response.content.strip()
        try:
            result = _parse_classification(raw)
            match = "✓" if result.priority == expected else "✗"
            print(f"GOT:      {result.priority} (confidence={result.confidence:.2f}) {match}")
            print(f"REASON:   {result.reasoning}")
        except Exception as e:
            print(f"PARSE ERROR: {e}")
            print(f"RAW: {raw}")
        print()

    # Test with real DB tickets
    print("=== Processing real DB tickets ===\n")
    async with AsyncSessionLocal() as session:
        tickets = await get_new_tickets(session, limit=5)

    print(f"Found {len(tickets)} New tickets — processing first 3...\n")
    for ticket in tickets[:3]:
        print(f"Ticket #{ticket.id} | {ticket.source} | customer_id={ticket.customer_id}")
        print(f"MSG: {ticket.message[:80]}")
        state = await process_ticket(
            ticket_id=ticket.id,
            message=ticket.message,
            source=str(ticket.source),
            customer_id=ticket.customer_id,
        )
        c = state.classification
        print(f"RESULT: priority={c.priority} confidence={c.confidence:.2f} route={state.route}")
        print(f"REASON: {c.reasoning}")
        print()


if __name__ == "__main__":
    asyncio.run(run())
