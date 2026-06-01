"""
Stage 3: Knowledge base retrieval using TF-IDF cosine similarity.
Uses sklearn — already installed, zero model downloads needed.
"""

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

_KNOWLEDGE_DOCS = [
    {
        "id": "return-policy",
        "text": (
            "Return Policy: Customers may return most items within 30 days of delivery for a full refund. "
            "Electronics must be unopened and in original packaging to qualify. "
            "Defective or damaged items are eligible for return within 60 days. "
            "Items under $100 in value do not need to be returned — refund or replacement issued on confirmation. "
            "Return shipping is free for VIP members; standard members receive a prepaid label for defective items."
        ),
    },
    {
        "id": "refund-policy",
        "text": (
            "Refund Policy: Refunds are processed within 5–7 business days after the returned item is received. "
            "The refund is credited to the original payment method. "
            "VIP members receive expedited refund processing within 2–3 business days. "
            "If the item is defective and confirmed by support, a refund or replacement is issued without requiring return. "
            "Partial refunds may be issued for items returned with missing accessories."
        ),
    },
    {
        "id": "shipping-domestic",
        "text": (
            "Domestic Shipping: Standard shipping takes 5–7 business days. Express takes 1–2 business days. "
            "Free standard shipping on all orders over $50. "
            "Tracking numbers emailed within 24 hours of dispatch. "
            "Carriers: USPS, UPS, FedEx. Delivery to PO boxes via USPS only. "
            "Saturday delivery available for express orders placed before Thursday noon."
        ),
    },
    {
        "id": "shipping-international",
        "text": (
            "International Shipping: Available to 45+ countries. Standard 10–14 business days. "
            "Express international 5–7 business days. Carrier: DHL Express. "
            "Import duties, customs fees, and local taxes are buyer's responsibility. "
            "We provide customs documentation with all international shipments. "
            "Some restricted items (lithium batteries) may not ship to certain countries."
        ),
    },
    {
        "id": "order-tracking",
        "text": (
            "Order Tracking: Use your tracking number at track.store.com or the carrier's website. "
            "Tracking updates appear within 24–48 hours of dispatch. "
            "If tracking shows no updates for 5+ business days, contact support immediately. "
            "Lost-in-transit claims investigated within 3 business days. "
            "Confirmed lost shipments: replacement shipped or full refund at customer's choice."
        ),
    },
    {
        "id": "order-cancellation",
        "text": (
            "Order Cancellation: Orders can be cancelled within 24 hours of placement at no charge. "
            "After 24 hours, cancellation is not possible if the item has already shipped. "
            "Contact support immediately with your order ID to cancel. "
            "If unable to cancel because it has shipped, you may return it once received. "
            "Subscription orders can be cancelled anytime before the next billing cycle."
        ),
    },
    {
        "id": "damage-claims",
        "text": (
            "Damage Claims: Report damaged or defective items within 48 hours of delivery. "
            "Submit clear photos of the damage along with your order ID. "
            "Claims reviewed and resolved within 2 business days. "
            "Approved claims: replacement shipped at no cost, no return required for orders under $100. "
            "High-value damaged items: prepaid return label provided. "
            "Accidental damage after delivery is not covered."
        ),
    },
    {
        "id": "vip-benefits",
        "text": (
            "VIP Member Benefits: Priority support with guaranteed response within 2 hours. "
            "Free returns on all orders within 60 days, no questions asked. "
            "Exclusive discounts up to 20%. Expedited refund processing in 2–3 business days. "
            "Dedicated account manager for orders over $500. Early access to new products and sales. "
            "VIP status earned after $500 cumulative spend, maintained with $200+ annual spend."
        ),
    },
    {
        "id": "payment-billing",
        "text": (
            "Payment & Billing: We accept Visa, Mastercard, Amex, PayPal, Apple Pay, Google Pay. "
            "All transactions encrypted via TLS 1.3. We never store full card numbers. "
            "Invoices emailed automatically after purchase. "
            "Incorrect or double charges: contact support within 7 days with your order ID. "
            "Investigations resolved within 3–5 business days. "
            "Chargebacks without contacting support first may delay resolution."
        ),
    },
    {
        "id": "fraud-security",
        "text": (
            "Fraud & Account Security: If you suspect unauthorized charges or account compromise, contact support immediately. "
            "We will temporarily freeze your account pending investigation. "
            "File a report with your bank for unauthorized charges. "
            "Fraud investigations take 3–5 business days. "
            "Enable two-factor authentication in account settings for added security. "
            "We will never ask for your password via email or phone. "
            "Forward phishing emails to security@store.com."
        ),
    },
    {
        "id": "product-warranty",
        "text": (
            "Product Warranty: All electronics carry a 1-year manufacturer warranty against defects. "
            "Warranty does not cover physical damage, water damage, or modifications. "
            "File warranty claims with your order ID and description of the defect. "
            "Warranty replacements processed within 5–7 business days. "
            "Extended warranty plans (2–3 years) available at checkout for select products. "
            "Accessories carry a 90-day warranty."
        ),
    },
    {
        "id": "general-faq",
        "text": (
            "General FAQ: Support hours: 24/7 chat and email; phone Monday–Friday 9AM–6PM EST. "
            "Average email response: within 4 business hours. Order minimum: $10. "
            "Gift cards in $25, $50, $100 — never expire. "
            "Price match guarantee: contact support within 7 days of purchase. "
            "Bulk orders over $1000: contact sales@store.com. All prices in USD."
        ),
    },
]

_MAX_CHUNK_CHARS = 2000

_docs_text = [d["text"] for d in _KNOWLEDGE_DOCS]
_vectorizer = TfidfVectorizer(ngram_range=(1, 2), stop_words="english")
_matrix = _vectorizer.fit_transform(_docs_text)


def seed_knowledge_base() -> None:
    # Nothing to do — docs are in-memory at module load
    print(f"Knowledge base ready: {len(_KNOWLEDGE_DOCS)} documents (TF-IDF).")


def query_knowledge_base(
    query: str, n_results: int = 3
) -> tuple[list[str], float]:
    """
    Returns (chunks, retrieval_score) where retrieval_score is 0.0–1.0.
    Uses TF-IDF cosine similarity.
    """
    query_vec = _vectorizer.transform([query])
    sims = cosine_similarity(query_vec, _matrix)[0]

    top_indices = sims.argsort()[::-1][:n_results]
    top_scores = sims[top_indices]

    avg_score = float(top_scores.mean()) if len(top_scores) > 0 else 0.0
    # Scale: TF-IDF cosine rarely hits 1.0 — boost to be more useful
    retrieval_score = min(1.0, avg_score * 2.5)

    # Char-cap chunks
    chunks, total = [], 0
    for idx in top_indices:
        doc = _docs_text[idx]
        if total + len(doc) > _MAX_CHUNK_CHARS:
            break
        chunks.append(doc)
        total += len(doc)

    return chunks, retrieval_score
