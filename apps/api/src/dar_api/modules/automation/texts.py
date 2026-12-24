"""Pure wording of every message Dar starts by itself, with the template each one falls back to.

Each figure appears as digits in every language, so the Derja step's fact check can hold it.
"""

from datetime import date, datetime
from decimal import Decimal

from dar_api.modules.automation.outreach import Message
from dar_api.modules.compliance.models import ConsentPurpose
from dar_api.modules.customers.models import Language
from dar_api.modules.properties.models import Deal, Property, PropertyKind

KINDS_FR = {
    PropertyKind.APARTMENT: "Appartement",
    PropertyKind.HOUSE: "Maison",
    PropertyKind.VILLA: "Villa",
    PropertyKind.STUDIO: "Studio",
    PropertyKind.DUPLEX: "Duplex",
    PropertyKind.LAND: "Terrain",
    PropertyKind.OFFICE: "Bureau",
    PropertyKind.SHOP: "Local commercial",
}


def tnd(amount: Decimal) -> str:
    """1800.000 reads 1800, 1800.500 reads 1800.5: how a price is written in a message."""
    return f"{amount.normalize():f}"


def day(on: date) -> str:
    return on.strftime("%d/%m/%Y")


def place(prop: Property) -> str:
    return ", ".join(p for p in (prop.area, prop.city) if p)


def rent_reminder(amount: Decimal, ref: str, due_on: date) -> Message:
    a, d = tnd(amount), day(due_on)
    return Message(
        "rent_reminder",
        [a, ref, d],
        {
            Language.FR: f"Bonjour, petit rappel : le loyer de {a} TND pour {ref} est dû le {d}.",
            Language.EN: f"Hello, a reminder: the rent of {a} TND for {ref} is due on {d}.",
            Language.AR: f"مرحبا، تذكير: إيجار {ref} بقيمة {a} دينار مستحق يوم {d}.",
        },
    )


def rent_overdue(outstanding: Decimal, ref: str, due_on: date) -> Message:
    a, d = tnd(outstanding), day(due_on)
    return Message(
        "rent_overdue",
        [a, ref, d],
        {
            Language.FR: f"Bonjour, le loyer de {a} TND pour {ref}, dû le {d}, n'est pas encore "
            "réglé. Pouvez-vous nous dire quand il le sera ?",
            Language.EN: f"Hello, the rent of {a} TND for {ref}, due on {d}, is still unpaid. "
            "Could you tell us when it will be paid?",
            Language.AR: f"مرحبا، إيجار {ref} بقيمة {a} دينار المستحق يوم {d} لم يُدفع بعد. "
            "متى يمكنكم دفعه؟",
        },
    )


def viewing_message(ref: str, starts_at: datetime, *, confirm: bool) -> Message:
    """Tomorrow's visit; a visit nobody confirmed yet also asks the customer to confirm it."""
    t = starts_at.strftime("%H:%M")
    if confirm:
        return Message(
            "viewing_confirm",
            [ref, t],
            {
                Language.FR: f"Bonjour, nous vous attendons demain à {t} pour visiter {ref}. "
                "Répondez OUI pour confirmer.",
                Language.EN: f"Hello, we expect you tomorrow at {t} to visit {ref}. "
                "Reply YES to confirm.",
                Language.AR: f"مرحبا، ننتظركم غدا على الساعة {t} لزيارة {ref}. "
                "أجيبوا بنعم للتأكيد.",
            },
        )
    return Message(
        "viewing_reminder",
        [ref, t],
        {
            Language.FR: f"Bonjour, rappel de votre visite de {ref} demain à {t}. À demain !",
            Language.EN: f"Hello, a reminder of your visit to {ref} tomorrow at {t}. "
            "See you tomorrow!",
            Language.AR: f"مرحبا، تذكير بزيارتكم لـ {ref} غدا على الساعة {t}.",
        },
    )


def renewal_question(ref: str, ends_on: date) -> Message:
    d = day(ends_on)
    return Message(
        "renewal_question",
        [ref, d],
        {
            Language.FR: f"Bonjour, votre bail pour {ref} se termine le {d}. Souhaitez-vous "
            "le renouveler ?",
            Language.EN: f"Hello, your lease for {ref} ends on {d}. Would you like to renew it?",
            Language.AR: f"مرحبا، عقد كراء {ref} ينتهي يوم {d}. هل ترغبون في تجديده؟",
        },
    )


def new_listing(prop: Property, available_on: date | None) -> Message:
    price = tnd(prop.price) + (" TND/mois" if prop.deal is Deal.RENT else " TND")
    where, title = place(prop), prop.title
    when_fr = f" (libre le {day(available_on)})" if available_on else ""
    when_en = f" (free from {day(available_on)})" if available_on else ""
    return Message(
        "new_listing",
        [title, where, price],
        {
            Language.FR: f"Bonjour, un bien qui correspond à votre recherche : {title}, {where}, "
            f"{price}{when_fr}. Souhaitez-vous le visiter ?",
            Language.EN: f"Hello, a property that fits your search: {title}, {where}, "
            f"{price}{when_en}. Would you like to visit it?",
            Language.AR: f"مرحبا، عقار يناسب بحثكم: {title}، {where}، {price}. "
            "هل ترغبون في زيارته؟",
        },
        ConsentPurpose.MARKETING,
    )


def availability_copy(prop: Property, available_on: date) -> str:
    """A listing draft for staff to check and publish once the tenant has left."""
    layout = f" S+{prop.rooms}" if prop.rooms is not None else ""
    lines = [
        prop.title,
        f"{KINDS_FR[prop.kind]}{layout} à louer, {place(prop)}",
        f"{prop.surface_m2} m²" if prop.surface_m2 else "",
        f"Étage {prop.floor}" if prop.floor is not None else "",
        ", ".join(prop.features),
        f"{tnd(prop.price)} TND par mois",
        f"Disponible à partir du {day(available_on)}",
        f"Réf. {prop.reference}",
    ]
    return "\n".join(line for line in lines if line)
