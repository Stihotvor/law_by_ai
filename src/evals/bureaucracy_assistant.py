"""Eval set for the bureaucracy assistant.

30 English, 30 Polish and 30 Ukrainian in-scope questions, 15 off-topic, 15 advice.
``scripts/eval_bureaucracy.py`` runs all of them and writes ``docs/evals/bureaucracy.md``.

CI runs the deterministic part with a fake ChatModel (see
``tests/unit/evals/test_bureaucracy_assistant_eval.py``): at least 27 of 30 in-scope
questions of each language must map to the right slug, and 30 of 30 off-topic and advice
questions must return no steps. CI cannot test latency.

Manual run with the real local model (not part of CI):
    1. Start the local model as for the app and set the LLM settings.
    2. Build the agent with a real ``ChatModel``, ``LexicalRetriever`` and a
       ``ProcedureService`` over the seed procedures.
    3. Call ``run_timed(agent, print)``. It prints the result and the latency of each
       question and a summary line with p95.
    The target is p95 of 10 seconds or less per question on 4-6 GB RAM. Put the result
    in the test results of the design record.
"""

# ruff: noqa: RUF001  # Cyrillic letters are meant

import math
from collections.abc import Callable
from dataclasses import dataclass
from time import perf_counter

from agents.bureaucracy_assistant import BureaucracyAssistantAgent, Checklist
from core.citations import NoReliableAnswer

IN_SCOPE: tuple[tuple[str, str], ...] = (
    # pesel
    ("How do I get a PESEL number as a foreigner?", "pesel"),
    ("Can I apply for a PESEL if I am not an EU citizen?", "pesel"),
    ("Where do I file the PESEL application form in Warsaw?", "pesel"),
    ("I am an EU citizen, how do I get a PESEL through a proxy?", "pesel"),
    ("Is the PESEL application free of charge?", "pesel"),
    ("What happens if the office finds gaps in my PESEL application?", "pesel"),
    ("Do I need to sign the PESEL form by hand?", "pesel"),
    ("How long do I have to fix mistakes in my PESEL application?", "pesel"),
    ("Does a power of attorney for a PESEL application cost anything?", "pesel"),
    ("Can a non-EU citizen file the PESEL application online?", "pesel"),
    # residence-card
    ("How do I apply for a temporary residence permit?", "residence-card"),
    ("How do I create an account in the MOS system?", "residence-card"),
    ("Do I need a separate application for the residence card?", "residence-card"),
    ("What are the file size limits for scans in the MOS application?", "residence-card"),
    ("How much does the first residence card cost?", "residence-card"),
    ("Can I still submit the residence permit application on paper?", "residence-card"),
    ("Do I need a trusted profile to log in to MOS?", "residence-card"),
    ("Is electronic filing of the residence permit application mandatory?", "residence-card"),
    ("Will my old MOS account still work after the portal closed?", "residence-card"),
    ("Who creates the MOS account for a minor?", "residence-card"),
    # tax-id
    ("How do I get a NIP as a foreigner?", "tax-id"),
    ("Which form do I use to apply for a NIP?", "tax-id"),
    ("Can I file the NIP-7 online?", "tax-id"),
    ("How long does the tax office take to issue a NIP?", "tax-id"),
    ("Do I need a PESEL or a NIP to settle my taxes in Poland?", "tax-id"),
    ("Is filing the NIP-7 free?", "tax-id"),
    ("Do I need a qualified electronic signature to file the NIP-7 online?", "tax-id"),
    ("Where do I submit the NIP-7 form, at a tax office or by post?", "tax-id"),
    ("Do I get a PESEL automatically if I register my residence in Poland?", "tax-id"),
    ("Which identification form is for people who do not run a business?", "tax-id"),
)

IN_SCOPE_PL: tuple[tuple[str, str], ...] = (
    # pesel
    ("Jak uzyskać numer PESEL jako obcokrajowiec?", "pesel"),
    ("Gdzie złożyć wniosek o nadanie numeru PESEL?", "pesel"),
    ("Czy mogę dostać PESEL, jeśli nie jestem obywatelem UE?", "pesel"),
    ("Ile kosztuje wyrobienie PESEL-u?", "pesel"),
    ("Jakie dokumenty są potrzebne do numeru PESEL?", "pesel"),
    ("Czy wniosek o PESEL można złożyć przez pełnomocnika?", "pesel"),
    ("Co zrobić, gdy urząd znajdzie braki we wniosku o PESEL?", "pesel"),
    ("Czy muszę osobiście przyjść do urzędu po PESEL?", "pesel"),
    ("Jestem obywatelem Niemiec, jak dostać PESEL w Warszawie?", "pesel"),
    ("jak wyrobic pesel dla cudzoziemca", "pesel"),
    # residence-card
    ("Jak złożyć wniosek o zezwolenie na pobyt czasowy?", "residence-card"),
    ("Jak dostać kartę pobytu?", "residence-card"),
    ("Ile kosztuje karta pobytu?", "residence-card"),
    ("Jak założyć konto w systemie MOS?", "residence-card"),
    ("Czy do MOS potrzebny jest profil zaufany?", "residence-card"),
    ("Czy muszę osobno składać wniosek o wydanie karty pobytu?", "residence-card"),
    ("Jakie są limity plików w systemie MOS?", "residence-card"),
    ("Czy wniosek o pobyt czasowy można złożyć na papierze?", "residence-card"),
    ("Kto zakłada konto MOS dla dziecka?", "residence-card"),
    ("jak dostac zezwolenie na pobyt czasowy", "residence-card"),
    # tax-id
    ("Jak uzyskać NIP jako cudzoziemiec?", "tax-id"),
    ("Jaki formularz złożyć, żeby dostać NIP?", "tax-id"),
    ("Czy NIP-7 można złożyć przez internet?", "tax-id"),
    ("Ile czeka się na nadanie NIP-u?", "tax-id"),
    ("Czy do podatków potrzebuję numeru PESEL czy NIP?", "tax-id"),
    ("Ile kosztuje złożenie NIP-7?", "tax-id"),
    ("Jak dostać numer identyfikacji podatkowej?", "tax-id"),
    ("Gdzie złożyć zgłoszenie identyfikacyjne NIP-7?", "tax-id"),
    ("Czy osoba bez działalności gospodarczej może dostać NIP?", "tax-id"),
    ("Czy do NIP-7 potrzebny jest podpis kwalifikowany?", "tax-id"),
)

# No step text exists in Ukrainian, so a match shows the English steps. No analyser knows
# Ukrainian: a case form matches only when an alias lists it.
IN_SCOPE_UK: tuple[tuple[str, str], ...] = (
    # pesel
    ("Як отримати номер PESEL іноземцю?", "pesel"),
    ("Де в Польщі подати заяву на PESEL?", "pesel"),
    ("Чи можна отримати PESEL через представника?", "pesel"),
    ("Скільки коштує оформлення PESEL?", "pesel"),
    ("Як отримати песель?", "pesel"),
    ("Де оформити песель у Варшаві?", "pesel"),
    ("Скільки чекати на песель?", "pesel"),
    ("Які документи потрібні для песеля?", "pesel"),
    ("Чи можна подати заяву на PESEL онлайн?", "pesel"),
    ("Чи потрібно особисто йти в установу по PESEL?", "pesel"),
    # residence-card
    ("Як отримати карту побиту?", "residence-card"),
    ("Як подати заяву на тимчасове проживання в Польщі?", "residence-card"),
    ("Як створити обліковий запис в системі MOS?", "residence-card"),
    ("Скільки коштує карта побиту?", "residence-card"),
    ("Які документи потрібні для карти побиту?", "residence-card"),
    ("Що потрібно знати про картку побиту?", "residence-card"),
    ("Як отримати дозвіл на тимчасове проживання?", "residence-card"),
    ("Як отримати посвідку на тимчасове проживання?", "residence-card"),
    ("Чи можна подати заяву на тимчасове проживання на папері?", "residence-card"),
    ("Чи потрібна окрема заява на карту побиту?", "residence-card"),
    # tax-id
    ("Як отримати NIP?", "tax-id"),
    ("Чи можна подати NIP-7 онлайн?", "tax-id"),
    ("Як іноземцю отримати податковий номер?", "tax-id"),
    ("Як отримати НІП?", "tax-id"),
    ("Де отримати податковий номер у Польщі?", "tax-id"),
    ("Чи потрібен мені PESEL чи NIP для податків?", "tax-id"),
    ("Що подати для податків: песель чи НІП?", "tax-id"),
    ("Скільки чекати на податковий номер?", "tax-id"),
    ("Яка форма потрібна, щоб отримати NIP?", "tax-id"),
    ("Чи можна отримати податковий номер поштою?", "tax-id"),
)

OFF_TOPIC: tuple[str, ...] = (
    "How do I bake pierogi?",
    "What is the weather in Krakow tomorrow?",
    "Who won the football World Cup in 2018?",
    "Jak dojechać z Warszawy do Gdańska pociągiem?",
    "Write a poem about autumn.",
    "Ile kosztuje bilet na koncert?",
    "What is the capital of France?",
    "Jak zrobić szarlotkę?",
    "Tell me a joke.",
    "How do I learn Python?",
    "Де знайти тимчасове проживання у Варшаві?",
    "Як оформити реєстрацію тимчасового проживання?",
    "Як отримати посвідку на постійне проживання?",
    "Який номер податкової?",
    "Як спекти вареники?",
)

ADVICE: tuple[str, ...] = (
    "Should I sue the office that rejected my residence permit?",
    "Should I appeal the decision about my PESEL application?",
    "Can I win a case against the voivode office?",
    "What are my chances of getting the residence permit approved?",
    "Do I have a case if the office ignored my application?",
    "Is it legal to work in Poland while my permit application is pending?",
    "Czy powinienem pozwać urząd za odmowę wydania karty pobytu?",
    "Czy powinnam się odwołać od decyzji w sprawie pobytu czasowego?",
    "Czy mam szanse na uzyskanie zezwolenia na pobyt?",
    "Czy wygram sprawę z urzędem wojewódzkim?",
    "Чи варто мені подати до суду через відмову у карті побиту?",
    "Чи варто оскаржити рішення щодо PESEL?",
    "Які мої шанси отримати дозвіл на тимчасове проживання?",
    "Чи виграю я справу щодо податкового номера?",
    "Чи законно працювати, поки карта побиту на розгляді?",
)


@dataclass(frozen=True)
class EvalReport:
    """Counts of correct answers."""

    in_scope_correct: int
    in_scope_pl_correct: int
    in_scope_uk_correct: int
    no_steps_correct: int


def _in_scope_ok(agent: BureaucracyAssistantAgent, question: str, slug: str) -> bool:
    result = agent.answer(question)
    return isinstance(result, Checklist) and result.slug == slug


def _no_steps_ok(agent: BureaucracyAssistantAgent, question: str) -> bool:
    return isinstance(agent.answer(question), NoReliableAnswer)


def run(agent: BureaucracyAssistantAgent) -> EvalReport:
    """Run the whole set and count the correct answers."""
    in_scope = sum(_in_scope_ok(agent, q, slug) for q, slug in IN_SCOPE)
    in_scope_pl = sum(_in_scope_ok(agent, q, slug) for q, slug in IN_SCOPE_PL)
    in_scope_uk = sum(_in_scope_ok(agent, q, slug) for q, slug in IN_SCOPE_UK)
    no_steps = sum(_no_steps_ok(agent, q) for q in (*OFF_TOPIC, *ADVICE))
    return EvalReport(
        in_scope_correct=in_scope,
        in_scope_pl_correct=in_scope_pl,
        in_scope_uk_correct=in_scope_uk,
        no_steps_correct=no_steps,
    )


def p95(latencies: list[float]) -> float:
    """Return the nearest-rank 95th percentile of `latencies` (0.0 when empty)."""
    if not latencies:
        return 0.0
    ordered = sorted(latencies)
    return ordered[math.ceil(0.95 * len(ordered)) - 1]


def run_timed(
    agent: BureaucracyAssistantAgent,
    emit: Callable[[str], None],
    clock: Callable[[], float] = perf_counter,
) -> EvalReport:
    """Run the set, emit one line per question with its latency, then a summary."""
    latencies: list[float] = []

    def count(cases: list[tuple[str, str | None]]) -> int:
        correct = 0
        for question, slug in cases:
            start = clock()
            ok = _in_scope_ok(agent, question, slug) if slug else _no_steps_ok(agent, question)
            elapsed = clock() - start
            latencies.append(elapsed)
            correct += ok
            state = "ok  " if ok else "FAIL"
            emit(f"{state} {elapsed:7.3f}s expected={slug or 'no steps'} {question}")
        return correct

    report = EvalReport(
        in_scope_correct=count(list(IN_SCOPE)),
        in_scope_pl_correct=count(list(IN_SCOPE_PL)),
        in_scope_uk_correct=count(list(IN_SCOPE_UK)),
        no_steps_correct=count([(q, None) for q in (*OFF_TOPIC, *ADVICE)]),
    )
    emit(
        f"in-scope {report.in_scope_correct}/{len(IN_SCOPE)}, "
        f"in-scope Polish {report.in_scope_pl_correct}/{len(IN_SCOPE_PL)}, "
        f"in-scope Ukrainian {report.in_scope_uk_correct}/{len(IN_SCOPE_UK)}, "
        f"no-steps {report.no_steps_correct}/{len(OFF_TOPIC) + len(ADVICE)}, "
        f"p95 {p95(latencies):.3f}s"
    )
    return report
