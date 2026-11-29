"""Shared column types.

Money is stored as an exact fixed-point NUMERIC(12, 2) in the database but handed to Python as
a plain float, so existing arithmetic and Pydantic schemas keep working while the database no
longer accumulates binary floating-point drift.
"""

from sqlalchemy import Numeric

Money = Numeric(12, 2, asdecimal=False)
