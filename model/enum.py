from model.enum_with_get_value import EnumWithGetValue


class Strategy(EnumWithGetValue):
    IMP = "Bougie impulsive"
    B9H = "Bougie de 9h"
    B9HTC = "Bougie de 9h (time cut)"
    G9H = "Bougie de 9h GER40"
    G9HSL = "Bougie de 9h GER40 (lot unique)"
    B9HWS = "Bougie de 9h (wide-range structural stop)"
    G9HIC = "Bougie de 9h GER40 (bougie impulsive)"
    G9HICD = "Bougie de 9h GER40 (bougie impulsive, 2 lots)"
    G9HICMH = "Bougie de 9h GER40 (bougie impulsive, MM50 h1)"
    G9HICMD = "Bougie de 9h GER40 (bougie impulsive, MM50 daily)"
    C5M = "Combo GER40 5m"
    C15M = "Combo GER40 15m"
    C1H = "Combo GER40 h1"
    BH = "Breakout haussier"
    C200 = "Cassure mm200"
    CRANGE = "Cassure de range"
    ROB = "Cassure de ROB"
    COMBO = "Combo"
    CONG = "Congestion"
    DIV = "Dividende"
    DINS = "Double inside bar"
    EH = "Engloblante haussière"
    INTRA = "Intraday"
    IVT = "IVT"
    FLUX = "Journée flux"
    R7 = "Rebond mm7"
    R20 = "Rebond mm20"
    R50 = "Rebond mm50"
    R200 = "Rebond mm200"
    PPBBH1 = "Ping pong BBH 1"
    RES = "Résultat d'entreprise"
    REVERSE = "Revere"
    ROULEMENT = "Roulement"
    SI = "Stratagème de l'impulsion"
    SCT = "Support court terme"
    SMT = "Support moyen terme"
    SLT = "Support long terme"
    SW = "Swing ivt"
    TF = "Trendfollowing"
    VS = "Vente cassure de support"
    VR = "Vente de résistance"
    VB = "Vente plus bas"
    YOLO = "Yolo"


class Signal(EnumWithGetValue):
    BBB = "BBH"
    BBH = "BBB"
    BO5M = "Breakout 5m"
    BO15M = "Breakout 15m"
    BOH1 = "Breakout h1"
    BOH4 = "Breakout h4"
    BHD = "Breakout daily"
    BHW = "Breakout weekly"
    ENGLO = "Englobante"
    DOUBLE_TOP = "Double top"
    FIBO = "Fibo 50%"
    POL = "Polarité"
    RP = "Reprise de l'open"
    TOU = "Touchette zone de prix"
    TMM7 = "Touchette mm7"
    TMM20 = "Touchette mm20"
    TMM50 = "Touchette mm50"
    TMM200 = "Touchette mm200"
    NONE = "No signal"


class Currency(EnumWithGetValue):
    EURO = "EUR"
    USD = "USD"
    JPY = "JPY"


class AssetType(EnumWithGetValue):
    WARRANT = "WarrantOpenEndKnockOut"
    WARRANT_KNOCK_OUT = "WarrantKnockOut"
    ETF = "Etf"
    ETC = "Etc"
    TURBO = "MiniFuture"
    STOCK = "Stock"
    INDEX = "StockIndex"
    CFDINDEX = "CfdOnIndex"
    CFDFUTURE = "CfdOnFutures"
    CRYPTO = "Crypto"

    @staticmethod
    def all_saxo_values():
        values = filter(lambda x: x != AssetType.CRYPTO, AssetType)
        return ",".join(values)


class Direction(EnumWithGetValue):
    BUY = "Buy"
    SELL = "Sell"


class TriggerOrder(EnumWithGetValue):
    ABOVE = "above"
    BELLOW = "below"


class OrderType(EnumWithGetValue):
    LIMIT = "limit"
    STOP = "stop"
    OPEN_STOP = "open_stop"
    OCO = "oco"
    STOP_LIMIT = "stoplimit"
    MARKET = "market"


class TradeLevel(EnumWithGetValue):
    FULL_TRADING_AND_CHAT = "FullTradingAndChat"
    ORDERS_ONLY = "OrdersOnly"


class LineType(EnumWithGetValue):
    HIGH = "high"
    LOW = "low"


class AlertType(EnumWithGetValue):
    CONGESTION20 = "congestion20"
    CONGESTION100 = "congestion100"
    COMBO = "combo"
    COMBO_WEEKLY = "combo_weekly"
    DOUBLE_TOP = "double_top"
    DOUBLE_BOTTOM = "double_bottom"
    DOUBLE_INSIDE_BAR = "double_inside_bar"
    CONTAINING_CANDLE = "containing_candle"
    MM50_TOUCH = "mm50_touch"
    MM200_TOUCH = "mm200_touch"
    MM7_BREAK = "mm7_break"


class OpenOrderType(EnumWithGetValue):
    LIMIT = "Limit"
    STOP = "Stop"
    STOP_IF_TRADED = "StopIfTraded"
    STOP_LIMIT = "StopLimit"


class OrderStatus(EnumWithGetValue):
    WORKING = "Working"


class OrderDurationType(EnumWithGetValue):
    GOOD_TILL_CANCEL = "GoodTillCancel"
    DAY_ORDER = "DayOrder"
    GOOD_TILL_DATE = "GoodTillDate"


class BreakEvenStatus(EnumWithGetValue):
    PROTECTED = "protected"
    ELIGIBLE = "eligible"
    NOT_ELIGIBLE = "not_eligible"


class Exchange(EnumWithGetValue):
    SAXO = "saxo"
    BINANCE = "binance"
    OUINEX = "ouinex"

    def is_crypto(self) -> bool:
        return self in (Exchange.BINANCE, Exchange.OUINEX)


class Conviction(EnumWithGetValue):
    HIGH = "high"
    WATCH = "watch"
    NOISE = "noise"


class SlackChannel(EnumWithGetValue):
    STOCK = "#stock"
    WORKFLOWS = "#workflows"
    WORKFLOWS_STOCK = "#workflows-stock"
    ERRORS = "#errors"


class ExitReason(EnumWithGetValue):
    STOP_LOSS = "stop_loss"
    BREAK_EVEN = "break_even"
    TAKE_PROFIT = "take_profit"
    END_OF_DAY = "end_of_day"
    END_OF_RUN = "end_of_run"
    TIME_CUT = "time_cut"
    TRAILING_STOP = "trailing_stop"


class DayStatus(EnumWithGetValue):
    NO_DATA = "no_data"
    NO_TRADE = "no_trade"
    TRADED = "traded"


class Provenance(EnumWithGetValue):
    """Where a market-derived response's data actually came from.

    Carried on every such response so a simulated series can never be read
    as a live one.
    """

    LIVE = "live"
    SIMULATED = "simulated"


class IndicatorName(EnumWithGetValue):
    """The indicators an asset-analysis snapshot can carry.

    Each maps to a (minimum bars, callable) entry in the bundle service. The
    spread is wide - 7 bars for MM7, 235 for MACD0LAG - which is why a
    request names the ones it wants rather than always taking all of them.
    """

    MM7 = "mm7"
    MM20 = "mm20"
    MM50 = "mm50"
    MM200 = "mm200"
    MM7_SLOPE = "mm7_slope"
    MM20_SLOPE = "mm20_slope"
    MM50_SLOPE = "mm50_slope"
    MM200_SLOPE = "mm200_slope"
    BOLLINGER = "bollinger"
    ATR = "atr"
    ADX = "adx"
    MACD0LAG = "macd0lag"


class MarketName(EnumWithGetValue):
    """Session hours, by name, for the instruments analysis looks at.

    A wire-safe way to name a market: the tool layer takes one of these and
    resolves it to the Market instance the candle builders need.

    Only the cash markets are here. model/market.py also defines
    DaxCfdMarket and EuCfdMarket, but those exist for the backtest engine's
    CFD session windows and no analysis path uses them, so listing them
    would put choices in the tool schema that lead nowhere.
    """

    EU = "eu"
    US = "us"


US_EXCHANGE_SUFFIXES = (":xnys", ":xnas", ":xase")


def market_name_from_symbol(symbol: str | None) -> MarketName:
    code = (symbol or "").lower()
    if code.endswith(US_EXCHANGE_SUFFIXES):
        return MarketName.US
    return MarketName.EU
