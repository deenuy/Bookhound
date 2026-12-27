"""A small synthetic law-firm collection with four searches that fail, or nearly fail, for different reasons.

    python evals/legal_cases.py build ../library-legal     writes the files
    python evals/legal_cases.py run                        prints the retrieval trace of each case
All names, facts and numbers are invented.
"""
import json
import random
import sys
from pathlib import Path

CASES = [
    ("vocabulary", "slip and fall", "Harbour Street intake memo"),
    ("identifier", "CV 2026 00417", "Scheduling order Bright v Tamarack"),
    ("fusion", "Hartwell indemnity cap", "Hartwell supply agreement"),
    ("buried", "how soon must we warn customers after hackers steal data", "Northgate master services agreement"),
]
NAMES = ["Adler", "Boateng", "Castellan", "Dubois", "Eriksen", "Farrow", "Gupta", "Hollis", "Ivers", "Jansen", "Kowal", "Lindqvist", "Mbeki", "Novak", "Okafor", "Petrov", "Quill", "Rossi", "Sato", "Tran", "Ueda", "Vance", "Weller", "Yilmaz"]


def documents() -> dict[str, str]:
    rng = random.Random(7)
    d = {}
    d["Matters/Harbour Street intake memo"] = ("Our client lost her footing on an unlit stairway in the building at Harbour Street and broke her wrist. The owner knew the stairwell light had failed "
        "for three weeks and posted no warning. We see a premises liability claim against the owner, with damages for medical costs and lost wages. Photographs of the staircase were taken the next morning.")
    for i, n in enumerate(NAMES[:8]):
        d[f"Accounts/Packing slip {n}"] = f"Packing slip for the {n} order. Compare this slip with the carton count before you sign. Return the slip to the mail room if any item is short. Order total {rng.randint(120, 900)} dollars."
    for y in range(2019, 2026):
        d[f"Office/Fall retreat {y}"] = f"The fall retreat in {y} will be held in October. Please register before fall enrolment closes. The fall schedule, travel details and dinner menu follow next week."
    d["Orders/Scheduling order Bright v Tamarack"] = ("Court file CV-2026-00417. The parties shall exchange affidavits of documents by 15 May 2026. Examinations for discovery shall be completed by 30 September 2026. The pre-trial conference is set for 12 January 2027.")
    for i, n in enumerate(NAMES[8:18]):
        d[f"Orders/Scheduling order {n}"] = f"Court file CV-2025-{rng.randint(100, 999):05d}. The parties shall exchange affidavits of documents by {rng.randint(1, 28)} March 2026. Examinations for discovery shall be completed by {rng.randint(1, 28)} August 2026. The pre-trial conference will follow."
    d["Contracts/Hartwell supply agreement"] = ("This supply agreement is between Hartwell Mills and the buyer. Hartwell shall deliver flour and grain each month to the buyer's bakery. Prices are fixed for one year. "
        "The indemnity cap is two million dollars. Deliveries that arrive late are credited on the next invoice. Grain that fails inspection is replaced within five days.")
    for i, n in enumerate(NAMES[:20]):
        d[f"Contracts/{n} services agreement"] = (f"Indemnity. {n} shall indemnify the customer against third party claims. The indemnity cap equals the fees paid in the prior twelve months. The indemnity does not apply to gross negligence. "
            f"The cap on liability and the indemnity survive termination of this agreement with {n}.")
    filler = ["The supplier shall provide the services with reasonable skill and care and shall keep records of the hours worked.", "Fees are invoiced monthly and are payable within thirty days of receipt of a correct invoice.",
              "Neither party may assign this agreement without the prior written consent of the other party.", "The supplier shall maintain professional insurance for the term of the agreement and for two years after it ends.",
              "Notices shall be sent by courier to the registered office of the party that receives them.", "This agreement is governed by the laws of Ontario and the parties attorn to its courts.",
              "Changes to the scope of the services require a written order signed by both project managers.", "The customer shall give the supplier access to its premises during normal working hours."]
    body = [rng.choice(filler) for _ in range(38)]
    body.insert(21, "Upon becoming aware of unauthorised access to personal information, the supplier shall notify affected individuals without undue delay and in any event within seventy-two hours.")
    d["Contracts/Northgate master services agreement"] = " ".join(body)
    for i, n in enumerate(NAMES[:10]):
        d[f"Mail/Customer note {n}"] = f"Please warn customers that the {n} portal will be down on Sunday. Customers asked how soon the new data export will be ready. Tell them we must finish testing first."
    for v in range(1, 16):
        state = " signed" if v == 9 else " draft"
        d[f"Matters/Moreno engagement letter version {v}{state}"] = (f"Engagement letter for Elena Moreno. We will act for you in the purchase of the property on Cedar Avenue. Our fee is {rng.randint(18, 30) * 100} dollars plus tax. "
            f"This engagement letter sets out the scope of our work. {'Signed by Elena Moreno on 4 June 2026.' if v == 9 else 'Draft for discussion.'}")
    return d


def build(root: Path) -> None:
    for name, text in documents().items():
        p = root / f"{name}.md"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(f"# {p.stem}\n\n{text}\n")
    print(len(documents()), "files")


def run() -> None:
    from bookhound.retrieval.diagnose import diagnose
    out = []
    for kind, q, name in CASES:
        r = diagnose(q, name, "eval", record=False)
        out.append({"case": kind, "query": q, "target": name, **r})
    print(json.dumps(out, indent=1, default=str))


if __name__ == "__main__":
    build(Path(sys.argv[2])) if sys.argv[1] == "build" else run()
