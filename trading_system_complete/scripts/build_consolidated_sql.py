"""
Script to build the consolidated SQL file from pg_dump output
Run: python scripts/build_consolidated_sql.py
"""
import re

# Read the processed schema
with open('sql/processed_schema.sql', encoding='utf-8') as f:
    content = f.read()

# Remove restrict/unrestrict pg_dump security lines
lines = content.split('\n')
lines = [l for l in lines if not (l.startswith('\\restrict') or l.startswith('\\unrestrict'))]
content = '\n'.join(lines)

# Remove pg_dump header boilerplate (keep from first CREATE EXTENSION or SET)
# Strip pg_dump specific header
content = re.sub(
    r'^--\n-- PostgreSQL database dump\n--\n\n-- Dumped from database version.*?SET row_security = off;\n',
    '',
    content,
    flags=re.DOTALL
)

header = """-- ============================================================================
-- TRADING SYSTEM - COMPLETE DATABASE SCHEMA (SINGLE CONSOLIDATED FILE)
-- Database: trading_db | PostgreSQL 16+
-- ============================================================================
-- IMPORTANT RULES:
--   1. NEVER DROP tables or columns - only ADD
--   2. All CREATE statements use IF NOT EXISTS (safe to re-run)
--   3. Run this to set up a fresh DB or verify an existing one
--   4. After fresh setup, run the MANUAL DATA SECTION at the bottom
-- ============================================================================
-- TABLE CATEGORIES:
--   [AUTO]  - Populated automatically by pipelines (needs Zerodha keys)
--   [MANUAL-DAILY]     - Insert fresh data every trading day
--   [MANUAL-WEEKLY]    - Update once per week
--   [MANUAL-MONTHLY]   - Update once per month
--   [MANUAL-QUARTERLY] - Update once per quarter
--   [MANUAL-HALF-YEAR] - Update twice a year
--   [MANUAL-YEARLY]    - Update once a year
--   [MANUAL-ONE-TIME]  - Initial setup only
--   [SYSTEM]           - Auto-managed by triggers/functions
-- ============================================================================

-- Enable required extensions
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";
CREATE EXTENSION IF NOT EXISTS "pg_trgm";

"""

with open('sql/COMPLETE_TRADING_SYSTEM_SCHEMA.sql', 'w', encoding='utf-8') as f:
    f.write(header)
    f.write(content)

print(f"Done. Lines: {len((header + content).splitlines())}")
