from aiogram.fsm.state import State, StatesGroup


class BuyStates(StatesGroup):
    discount_code = State()
    receipt = State()


class WalletStates(StatesGroup):
    amount = State()
    receipt = State()


class TicketStates(StatesGroup):
    subject = State()
    first_message = State()
    reply = State()


class AdminStates(StatesGroup):
    product_price = State()
    product_add_volume = State()
    product_add_title = State()
    product_add_price = State()
    inventory_add = State()
    user_search = State()
    direct_message = State()
    discount_user = State()
    ticket_reply = State()
    card_number = State()
    card_holder = State()
