"""Extend rule and simulator choices for pricing and fee events."""

import sqlalchemy as sa
from alembic import op

revision = "0008_compliance"
down_revision = "0007_financial_rules"
branch_labels = None
depends_on = None

RULES = ("INV_STOCKOUT", "DATA_STALE", "ADS_ACOS", "SALES_CONVERSION", "SALES_RETURNS")
COMPLIANCE = ("PRICE_MAP", "OFFER_LOST", "FEE_VARIANCE", "SLA_PENALTY")
SCENARIOS = ("FLASH_SALE", "RESTOCK", "RESET", "AD_BURN")


def replace_choices(table, column, name, options):
    op.drop_constraint(name, table, type_="check")
    op.alter_column(table, column, type_=sa.String(max(map(len, options))))
    choices = ", ".join(f"'{option}'" for option in options)
    op.create_check_constraint(name, table, f"{column} IN ({choices})")


def upgrade():
    replace_choices("rule_configs", "rule_type", "ruletype", RULES + COMPLIANCE)
    replace_choices("incidents", "rule_type", "incident_rule", RULES + COMPLIANCE)
    replace_choices("simulator_runs", "scenario", "scenario", SCENARIOS + ("FEE_AND_OFFER",))


def downgrade():
    replace_choices("simulator_runs", "scenario", "scenario", SCENARIOS)
    replace_choices("incidents", "rule_type", "incident_rule", RULES)
    replace_choices("rule_configs", "rule_type", "ruletype", RULES)
