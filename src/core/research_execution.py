"""Explicit conservative execution stress model, separate from legacy GUI fills.

Breakouts are simulated as stop-market (not guaranteed stop-limit fills). Limit
orders cannot execute beyond their limits. On a new entry bar, allow adverse
SLs but withhold favorable TP/BE extremes of unknown ordering. This is a stress
convention, not reconstructed tick data or a formal lower bound for all paths.
"""
from dataclasses import replace
from core.backtest import BacktestEngine


class ResearchExecutionEngine(BacktestEngine):
    def __init__(self, *args, execution_bps=0., fill_delay_minutes=0, **kwargs):
        super().__init__(*args, **kwargs)
        self.execution_bps=execution_bps
        self.fill_delay_minutes=fill_delay_minutes
        self.new_bar_checks=0

    def _check_orders(self, bar):
        if self.fill_delay_minutes:
            eligible=[o for o in self._pending_orders if bar.timestamp >= self.repo.bins[1][o.placed_at_idx].timestamp + self.fill_delay_minutes*60]
            withheld=[o for o in self._pending_orders if o not in eligible]
            self._pending_orders=eligible
            super()._check_orders(bar)
            if self._position==0:self._pending_orders+=withheld
        else:
            super()._check_orders(bar)

    def _fill_order(self, order, bar):
        old_price=order.limit_price;old_fee=self.maker_fee
        if order.stop_order:
            price=max(bar.open,old_price) if order.direction==1 else min(bar.open,old_price)
            order.limit_price=price*(1+order.direction*self.execution_bps/10000)
            self.maker_fee=self.taker_fee
        try:super()._fill_order(order,bar)
        finally:order.limit_price=old_price;self.maker_fee=old_fee

    def _check_sl_tp(self, bar):
        if self._position and bar.timestamp==self._entry_ts:
            self.new_bar_checks+=1
            price=self._entry_price
            bar=replace(bar,open=price,
                high=price if self._position==1 else max(price,bar.high),
                low=min(price,bar.low) if self._position==1 else price)
        super()._check_sl_tp(bar)

    def _close_position(self, ts, price, reason):
        if reason!='止盈':price*=1-self._position*self.execution_bps/10000
        super()._close_position(ts,price,reason)

    def _record_equity(self, bar):
        # Entry fees are deferred by the legacy cash ledger, but already owed.
        super()._record_equity(bar)
        if self._position:
            self.equity_curve[-1]=(bar.timestamp,self.equity_curve[-1][1]-self._entry_fee)
