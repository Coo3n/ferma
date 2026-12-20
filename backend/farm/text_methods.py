"""Способы ввода, общие для рецептов, пульта и исполнения."""

TEXT_METHODS = ("auto", "keyboard", "clipboard")


class AccountValue(str):
    """Значение поля, переданное прямо из ctx.account() в ctx.type()."""


def check_method(method, *, account=False, password=False):
    if not isinstance(method, str) or method not in TEXT_METHODS:
        raise ValueError("Неизвестный способ ввода. Выберите авто, клавиатуру или буфер.")
    if method == "clipboard" and (account or password):
        raise ValueError("Для паролей и данных аккаунта буфер Android недоступен.")
    return method
