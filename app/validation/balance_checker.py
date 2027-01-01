"""
Accounting validation and balance reconciliation module.
Verifies running balances and overall balance integrity across statement accounts.
Supports multi-account statements by performing reconciliation per account.
Uses decimal.Decimal internally to eliminate floating-point representation drift.
"""

from typing import List, Dict, Any, Optional
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from collections import defaultdict
from app.schemas.transaction import Transaction, BalanceValidationResult

THREE_DECIMAL_CURRENCIES = {"OMR", "BHD", "KWD", "JOD", "TND", "LYD", "IQD"}


def _to_dec(val: Any) -> Decimal:
    """Safely converts numeric or string values to finite Decimal."""
    if val is None:
        return Decimal("0.00")
    if isinstance(val, bool):
        raise ValueError(f"Boolean value is not a valid monetary amount: {val!r}")
    try:
        dec = Decimal(str(val))
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"Invalid monetary value: {val!r}") from exc
    if not dec.is_finite():
        raise ValueError(f"Non-finite monetary value: {val!r}")
    return dec


def _resolve_currency_decimals(
    transactions: List[Transaction],
    currency_decimals: Optional[int],
) -> int:
    """Determine decimal precision (defaulting to 3 for OMR/baisa-style currencies)."""
    if currency_decimals is not None:
        if isinstance(currency_decimals, bool) or not isinstance(currency_decimals, int) or not (0 <= currency_decimals <= 6):
            raise ValueError(f"currency_decimals must be an int in [0, 6], got {currency_decimals!r}")
        return currency_decimals
    for txn in transactions:
        if (txn.currency or "").strip().upper() in THREE_DECIMAL_CURRENCIES:
            return 3
    return 2


def validate_statement_balances(
    transactions: List[Transaction],
    opening_balance: Optional[float] = None,
    reported_closing_balance: Optional[float] = None,
    account_type: str = "deposit",  # "deposit" or "credit_card"
    currency_decimals: Optional[int] = None,
) -> BalanceValidationResult:
    """
    Perform accounting reconciliation over extracted transactions.
    Groups by account_id for multi-account statements.
    """
    if not transactions:
        return BalanceValidationResult(
            reconciled=True,
            total_debits=0.0,
            total_credits=0.0,
            net_change=0.0,
            discrepancy_count=0
        )

    decimals = _resolve_currency_decimals(transactions, currency_decimals)
    quantum = Decimal("10") ** (-decimals)
    step_tolerance = quantum
    closing_tolerance = quantum * 2

    # Group by account if multi-account present
    accounts_txns = defaultdict(list)
    for txn in transactions:
        acc_key = txn.account_id or "primary"
        accounts_txns[acc_key].append(txn)

    total_debits_dec = Decimal("0").quantize(quantum)
    total_credits_dec = Decimal("0").quantize(quantum)
    all_discrepancies: List[Dict[str, Any]] = []
    warnings: List[str] = []

    for acc_id, txns in accounts_txns.items():
        prev_balance_dec: Optional[Decimal] = None
        for idx, txn in enumerate(txns):
            amt_dec = _to_dec(txn.amount).quantize(quantum, rounding=ROUND_HALF_UP)
            if txn.direction == "debit":
                total_debits_dec += amt_dec
            elif txn.direction == "credit":
                total_credits_dec += amt_dec

            current_balance = txn.balance
            if current_balance is not None and prev_balance_dec is not None:
                cur_dec = _to_dec(current_balance).quantize(quantum, rounding=ROUND_HALF_UP)
                if account_type == "credit_card":
                    expected_dec = prev_balance_dec + (amt_dec if txn.direction == "debit" else -amt_dec)
                else:
                    expected_dec = prev_balance_dec + (amt_dec if txn.direction == "credit" else -amt_dec)
                
                diff_dec = (cur_dec - expected_dec).quantize(quantum, rounding=ROUND_HALF_UP)
                if abs(diff_dec) > step_tolerance:
                    all_discrepancies.append({
                        "account_id": acc_id,
                        "row_index": idx,
                        "date": txn.date,
                        "description": txn.description,
                        "amount": float(amt_dec),
                        "direction": txn.direction,
                        "previous_balance": float(prev_balance_dec),
                        "expected_balance": float(expected_dec),
                        "actual_balance": float(cur_dec),
                        "difference": float(diff_dec)
                    })
            if current_balance is not None:
                prev_balance_dec = _to_dec(current_balance).quantize(quantum, rounding=ROUND_HALF_UP)

    total_debits = float(total_debits_dec)
    total_credits = float(total_credits_dec)
    net_change = float(total_credits_dec - total_debits_dec)

    calculated_closing = None
    if opening_balance is not None and len(accounts_txns) == 1:
        op_dec = _to_dec(opening_balance).quantize(quantum, rounding=ROUND_HALF_UP)
        if account_type == "credit_card":
            calc_dec = op_dec + total_debits_dec - total_credits_dec
        else:
            calc_dec = op_dec + total_credits_dec - total_debits_dec
        
        calculated_closing = float(calc_dec)
        
        if reported_closing_balance is not None:
            rep_dec = _to_dec(reported_closing_balance).quantize(quantum, rounding=ROUND_HALF_UP)
            diff_closing = abs(rep_dec - calc_dec)
            if diff_closing > closing_tolerance:
                msg = (
                    f"Closing balance mismatch: reported={float(rep_dec):.{decimals}f}, "
                    f"calculated={float(calc_dec):.{decimals}f} (diff={float(diff_closing):.{decimals}f})"
                )
                warnings.append(msg)

    if all_discrepancies:
        warnings.append(f"{len(all_discrepancies)} running balance step discrepancies detected.")

    is_reconciled = (len(all_discrepancies) == 0 and len(warnings) == 0)

    return BalanceValidationResult(
        reconciled=is_reconciled,
        opening_balance=opening_balance,
        closing_balance=reported_closing_balance,
        calculated_closing_balance=calculated_closing,
        total_debits=total_debits,
        total_credits=total_credits,
        net_change=net_change,
        discrepancy_count=len(all_discrepancies),
        discrepancies=all_discrepancies,
        warnings=warnings
    )
