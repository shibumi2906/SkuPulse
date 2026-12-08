"""Extend the existing rule and scenario enums without rewriting observations."""

import sqlalchemy as sa
from alembic import op

revision = "0007_financial_rules"
down_revision = "0006_intelligence"
branch_labels = None
depends_on = None

RULES = ("INV_STOCKOUT", "DATA_STALE")
FINANCIAL = ("ADS_ACOS", "SALES_CONVERSION", "SALES_RETURNS")
SCENARIOS = ("FLASH_SALE", "RESTOCK", "RESET")


def replace_choices(table, column, name, options):
    op.drop_constraint(name, table, type_="check")
    op.alter_column(table, column, type_=sa.String(max(map(len, options))))
    choices = ", ".join(f"'{option}'" for option in options)
    op.create_check_constraint(name, table, f"{column} IN ({choices})")


def upgrade():
    replace_choices("rule_configs", "rule_type", "ruletype", RULES + FINANCIAL)
    replace_choices("incidents", "rule_type", "incident_rule", RULES + FINANCIAL)
    replace_choices("simulator_runs", "scenario", "scenario", SCENARIOS + ("AD_BURN",))


def downgrade():
    replace_choices("simulator_runs", "scenario", "scenario", SCENARIOS)
    replace_choices("incidents", "rule_type", "incident_rule", RULES)
    replace_choices("rule_configs", "rule_type", "ruletype", RULES)
