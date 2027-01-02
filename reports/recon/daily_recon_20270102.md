# 每日 Middle/Back Office 对账 2027-01-02 11:14:02

- ok: `True`
- account: `{'total_assets': 9971367.2, 'cash': 9405133.31, 'market_value': 566277.77, 'asset_balance': 9971367.2, 'balance': 9971367.2, 'frozen_cash': 0.0, 'frozen_commission': 0.0, 'position_profit': -28716.91, 'buy_wait_money': 0.0, 'sell_wait_money': 0.0, 'entrust_asset': 9971367.2, 'assure_asset': 9971367.2, 'total_debit': 0.0, 'fetch_balance': 9405133.31, 'commission': 0.0, 'pre_balance': 9971367.2, 'init_balance': 0.0, 'frozen_margin': 0.0, 'stock_value': 1158.0, 'fund_value': 0.0, 'loan_value': 565119.77, 'today_buy_balance': None, 'today_sell_balance': None, 'cash_in': 0.0, 'curr_margin': 566233.89}`
- raw_account_fields: `{'asset_balance': 9971367.2, 'balance': 9971367.2, 'frozen_cash': 0.0, 'frozen_commission': 0.0, 'position_profit': -28716.91, 'buy_wait_money': 0.0, 'sell_wait_money': 0.0, 'entrust_asset': 9971367.2, 'assure_asset': 9971367.2, 'total_debit': 0.0, 'fetch_balance': 9405133.31, 'commission': 0.0, 'pre_balance': 9971367.2, 'init_balance': 0.0, 'frozen_margin': 0.0, 'stock_value': 1158.0, 'fund_value': 0.0, 'loan_value': 565119.77, 'today_buy_balance': None, 'today_sell_balance': None, 'cash_in': 0.0, 'curr_margin': 566233.89}`
- market_vs_margin_gap: `43.88`
- positions: 26, mv_sum=566277.77, unrealized=-28716.91
- breaks: none
- daily_change: {'prev_date': '2026-12-31', 'total_change': 1.26, 'cash_change': 0.0, 'market_change': 0.0}
- stock_extra=['600000'] stock_missing=[]
- limitations: company actions/dividends/interest not in snapshot; P&L attribution by trade/cash not exact without fills; QMT total = cash + m_dCurrMargin; market_vs_margin_gap is valuation basis difference, not cash loss
