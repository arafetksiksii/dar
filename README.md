# Dar

An AI operating system for Tunisian real estate agencies (sales and rentals). One agent per agency answers customers on WhatsApp in their own language (Tunisian Derja, French, Arabic), matches properties, books viewings, runs rental renewals and keeps the agency's records, under rules the agency controls.

The full plan is in [docs/blueprint.pdf](docs/blueprint.pdf).

## Layout

- `apps/api`: Python, FastAPI, SQLAlchemy on PostgreSQL 18 with row-level security per agency.
- `apps/web`: Next.js dashboard (to come).
