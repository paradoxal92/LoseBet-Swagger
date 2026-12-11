from decimal import Decimal, InvalidOperation


class Problem(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def hundredths(value, minimum, maximum):
    if type(value) not in (int, float, str):
        raise Problem("Введите число или десятичную строку")
    raw = str(value)
    if len(raw) > 16 or not raw.isascii() or not raw.replace(".", "", 1).isdigit():
        raise Problem("Неверный формат числа")
    try:
        number = Decimal(raw)
    except InvalidOperation:
        raise Problem("Неверное число")
    if number.as_tuple().exponent < -2 or not Decimal(str(minimum)) <= number <= Decimal(str(maximum)):
        raise Problem("Значение вне диапазона или больше двух знаков после точки")
    return int(number * 100)


def payout(stake, odds):
    return (stake * odds + 50) // 100


def decimal_values(data, *fields):
    return {**data, **{key: data[key] / 100 for key in fields}}


def label(data, key, maximum=80):
    value = data.get(key)
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= maximum:
        raise Problem("Проверьте поле " + key)
    return value.strip()
