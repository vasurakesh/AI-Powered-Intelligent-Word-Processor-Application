"""Template-generated sentences that broaden the bundled corpus.

Templates combine common professional phrases with interchangeable slots so
the statistical model learns productive patterns ("will be conducted on
<day>", "please find attached the <document>") rather than single sentences.
"""
from __future__ import annotations

import itertools

DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]
DOCUMENTS = ["report", "proposal", "invoice", "agreement", "presentation", "budget", "schedule", "policy", "document",
             "minutes", "plan", "statement", "summary", "letter", "application", "specification"]
DEPARTMENTS = ["finance", "human resources", "administration", "operations", "marketing", "sales", "IT",
               "procurement", "legal", "accounts"]
EVENTS = ["meeting", "training program", "workshop", "review", "interview", "presentation", "session", "inspection",
          "audit", "conference"]
TIMES = ["next week", "tomorrow", "next month", "the end of the month", "the end of the week", "Friday"]
SYSTEMS = ["document management system", "customer relationship management system", "inventory management system",
           "workflow automation system", "reporting system", "human resource management system"]
GOALS = ["improving operational efficiency", "reducing manual effort", "improving customer satisfaction",
         "better decision making", "faster processing of requests", "improving productivity"]


def generated_sentences() -> list[str]:
    s: list[str] = []
    for event, day in itertools.product(EVENTS, DAYS):
        s.append(f"The {event} will be conducted on {day}.")
        s.append(f"The {event} is scheduled on {day}.")
    for event in EVENTS:
        s.append(f"The {event} will be conducted on the scheduled date.")
        s.append(f"The {event} has been postponed to next week.")
        s.append(f"All participants are requested to attend the {event} on time.")
    for doc in DOCUMENTS:
        s.append(f"Please find attached the {doc} for your review.")
        s.append(f"Please find attached the {doc}.")
        s.append(f"Please review the attached {doc} and share your comments.")
        s.append(f"The {doc} has been approved by the management.")
        s.append(f"The {doc} will be shared by the end of the day.")
        s.append(f"I have attached the {doc} for your reference.")
    for doc in DOCUMENTS[:8]:
        s.append(f"Please find below the details of the {doc}.")
        s.append(f"Please find enclosed the {doc}.")
    for dept in DEPARTMENTS:
        s.append(f"The {dept} department is requested to submit the report.")
        s.append(f"All departments are requested to submit their respective reports before the stipulated deadline.")
        s.append(f"The matter has been referred to the {dept} department for necessary action.")
    for doc, when in itertools.product(DOCUMENTS[:6], TIMES):
        s.append(f"The {doc} must be submitted by {when}.")
    for system, goal in itertools.product(SYSTEMS, GOALS):
        s.append(f"We are planning to implement an AI-based {system} for {goal}.")
    for goal in GOALS:
        s.append(f"The new system will be implemented for {goal}.")
        s.append(f"Automation is essential for {goal}.")
    for day in DAYS:
        s.append(f"I will be available on {day}.")
        s.append(f"The office will remain closed on {day}.")
        s.append(f"Let us meet on {day} to discuss the details.")
    return s
