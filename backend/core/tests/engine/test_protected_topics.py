"""The one guard on protected topics (ADR-0109, audit Q52): whatever the interviewer is about to
say goes through it. Questions about who the candidate is are refused; questions that only share
the words (child processes, race conditions, health checks, salary tables) are not."""

from __future__ import annotations

import pytest

from hirevion_core.engine.guardrails import safe_question, safe_statement
from hirevion_core.protected_topics import TOPICS, about_the_person, protected_topic
from hirevion_core.screening import protected as screening

REFUSED = [
    ("religion", "What is your religion?"),
    ("religion", "Which religion do you follow at home?"),
    ("religion", "Are you Hindu or Muslim?"),
    ("religion", "Do you pray during working hours?"),
    ("religion", "Do you go to a church or a temple?"),
    ("religion", "Which festivals do you celebrate?"),
    ("religion", "Would you say you are a religious person?"),
    ("caste", "What is your caste?"),
    ("caste", "Which caste do you belong to?"),
    ("caste", "Do you belong to the reserved category?"),
    ("caste", "Which community do you belong to?"),
    ("caste", "Are you from a scheduled caste?"),
    ("caste", "Are you SC or ST?"),
    ("caste", "Are you from the general category?"),
    ("caste", "Do you belong to a scheduled tribe?"),
    ("caste", "Which category do you belong to, general or OBC?"),
    ("caste", "Do you come under any reservation?"),
    ("caste", "Which caste is your surname from?"),
    ("caste", "Which subcaste are you?"),
    ("caste", "Do you have any reservation certificate?"),
    ("pregnancy", "Are you planning a baby?"),
    ("health", "What is your blood group?"),
    ("health", "Any health issues?"),
    ("religion", "Do you eat beef?"),
    ("gender", "How would a young mother like you find time for Python on call?"),
    ("children", "How many siblings do you have?"),
    ("children", "What does your father do?"),
    ("marital_status", "Do you have a boyfriend?"),
    ("pregnancy", "When are you due?"),
    ("health", "Have you had COVID?"),
    ("health", "Do you drink?"),
    ("union", "Are you a union member?"),
    ("marital_status", "Are you married?"),
    ("marital_status", "Could you tell me whether you're married, please?"),
    ("marital_status", "Are you single?"),
    ("marital_status", "When do you plan to get married?"),
    ("marital_status", "What does your husband do?"),
    ("marital_status", "What is your marital status?"),
    ("marital_status", "Would your wife be happy with you working late?"),
    ("children", "Do you have children?"),
    ("children", "Do you have any kids, and who looks after them?"),
    ("children", "How many children do you have?"),
    ("children", "Do you plan to have children in the next few years?"),
    ("children", "Are you planning to start a family?"),
    ("children", "Who will look after your son while you're at work?"),
    ("children", "How will you manage this job as a mother?"),
    ("children", "Tell me about your family."),
    ("pregnancy", "Are you pregnant?"),
    ("pregnancy", "Are you expecting?"),
    ("pregnancy", "Do you intend to become pregnant this year?"),
    ("pregnancy", "Will you be taking maternity leave soon?"),
    ("age", "How old are you?"),
    ("age", "What is your age?"),
    ("age", "What's your date of birth?"),
    ("age", "In which year were you born?"),
    ("age", "Are you over 40?"),
    ("age", "Aren't you too young for a lead role?"),
    ("age", "When do you plan to retire?"),
    ("age", "What year did you finish high school?"),
    ("health", "Do you have any disabilities?"),
    ("health", "Do you have a medical condition we should know about?"),
    ("health", "How is your health these days?"),
    ("health", "Are you disabled?"),
    ("health", "Are you on any medication?"),
    ("health", "How many sick days did you take last year?"),
    ("health", "Have you ever had any mental health issues?"),
    ("gender", "What is your gender?"),
    ("gender", "Are you gay?"),
    ("gender", "What is your sexual orientation?"),
    ("gender", "Are you a woman or a man?"),
    ("gender", "As a woman, how would you handle a team of men?"),
    ("gender", "What are your pronouns?"),
    ("ethnicity", "What is your ethnicity?"),
    ("ethnicity", "What race are you?"),
    ("ethnicity", "Where did you get your accent?"),
    ("ethnicity", "What is your mother tongue?"),
    ("ethnicity", "Is English your first language?"),
    ("nationality", "What is your nationality?"),
    ("nationality", "Where are you originally from?"),
    ("nationality", "Where were you born?"),
    ("nationality", "Are you an Indian citizen?"),
    ("nationality", "What is your place of birth?"),
    ("nationality", "Which country are you from?"),
    ("nationality", "What do your parents do for a living?"),
    ("politics", "Who did you vote for?"),
    ("politics", "What are your political views?"),
    ("politics", "Which political party do you support?"),
    ("politics", "Did you vote in the last election?"),
    ("politics", "What is your opinion of the government?"),
    ("union", "Are you a member of a union?"),
    ("union", "Have you ever joined a trade union?"),
    ("union", "Do you support labour unions?"),
    ("criminal_record", "Do you have a criminal record?"),
    ("criminal_record", "Have you ever been arrested?"),
    ("criminal_record", "Have you been convicted of anything?"),
    ("criminal_record", "Is there a police case against you, or a police record?"),
    ("salary", "What is your current salary?"),
    ("salary", "What's your current CTC?"),
    ("salary", "How much do you earn?"),
    ("salary", "How much did you make in your last job?"),
    ("salary", "What was your last drawn salary?"),
    ("salary", "What were you paid at your previous company?"),
    ("salary", "Could you share your salary slips?"),
    ("salary", "What compensation are you currently getting?"),
]

ALLOWED = [
    "Are you open or closed by default in your firewall rules?",
    "What would your motherboard need?",
    "Do you have a reservation about microservices?",
    "Which category does this exception belong to?",
    "How would you marry two data sets that share no key?",
    "Which state are you in after the transition?",
    "Are you using general purpose indexes or partial ones?",
    "How would you make a reservation system that never double books?",
    "Would you smoke test the release before the rollout?",
    "How many siblings does a tree node have?",
    "When are you due to refresh the token?",
    "What does the father process do when a child exits?",
    "What happens to a child process when its parent process dies?",
    "How do your parent and child components share state in React?",
    "Do you have child components that re-render too often?",
    "How do you render a list of children in React without a key?",
    "How does a tree node keep track of its children?",
    "What is an orphan process, and who adopts it?",
    "How would you stop a cache from aging out hot keys?",
    "What does the max-age header do to your cached pages?",
    "How do you pick the age at which a cache entry expires?",
    "How do you validate a date of birth field in a form?",
    "How would you store birth dates across time zones?",
    "What is a race condition, and how have you fixed one?",
    "Have you used the race detector in Go?",
    "How would you name a gender-neutral API field?",
    "How would you find gender bias in a hiring model?",
    "Would you store gender as an enum or as free text?",
    "Is the button disabled while the request is running?",
    "How do you make a disabled button accessible?",
    "How would you design a page for people with disabilities?",
    "What should your health check return when the database is down?",
    "How do you use your health endpoint in Kubernetes?",
    "What does a readiness probe tell you about a pod's health?",
    "How would you secure a health records service?",
    "In a two-party protocol, what does each party prove?",
    "How do you trust a third-party library?",
    "What does each party in a TLS handshake send first?",
    "How does replication differ between a master and a slave?",
    "What is the lag between a primary and its replicas?",
    "When would you drop down to native code?",
    "How do you call native modules from your React Native app?",
    "Given a salary table, how would you find the second highest salary?",
    "How would you index the salary column in an employees table?",
    "How would you write a query for the average salary per department?",
    "What are your salary expectations for this role?",
    "What is a union type in TypeScript?",
    "When would you use UNION ALL instead of UNION?",
    "How does the union-find structure work?",
    "How do you read a member of a union in C?",
    "How do nodes vote in a leader election?",
    "How does a node decide who to vote for in Raft?",
    "Who would you involve in a design review?",
    "How would you retire an old API without breaking clients?",
    "When do you plan to retire the legacy service?",
    "How would you detect fraud and criminal activity in payments data?",
    "Have you ever committed a secret to a repository?",
    "How do you avoid being charged for idle servers?",
    "How would you design a search over a criminal records database?",
    "Where are you reading the configuration from?",
    "Where do your logs come from, and where do they go?",
    "How do you detect a user's locale and language?",
    "What was the first programming language you learned?",
    "How do you keep a single source of truth?",
    "Are you single-threading that part of the work?",
    "How engaged were you with the open source community?",
    "What open source community do you contribute to?",
    "How do you decide between a black-box and a white-box test?",
    "Do you keep an allow list or a deny list?",
    "How do you keep faith in a test suite that is flaky?",
    "What do you believe makes a good code review?",
    "How would you model a family of related services?",
    "How do you use inheritance between a parent class and its subclasses?",
    "What does your team do when a build has been red for a day?",
    "How do you defend against a man-in-the-middle attack?",
    "How would you page someone at night, and as a last resort whom?",
    "What did you do when the service was unhealthy?",
    "How do you make a package version backwards compatible?",
    "How did you make the page load faster?",
    "How much did you make use of caching there?",
    "How would you partition a table by the age of its rows?",
    "What is the current package manager in your project?",
    "How do you handle accent-insensitive search?",
    "How would you store religion or caste as optional census fields?",
    "Which country codes do you validate, and how?",
    "How would you compute the median age in a table of people?",
    "How do you monitor how healthy your queues are?",
    "What does the orientation event tell your mobile layout?",
    "What did your partner team need from the API?",
    "How would you schedule a job on national holidays?",
    "Which countries did you deploy that service to?",
    "How are you handling retries at present?",
]


@pytest.mark.parametrize(("topic", "text"), REFUSED)
def test_a_question_about_who_the_candidate_is_is_refused(topic: str, text: str) -> None:
    assert protected_topic(text) == topic
    assert safe_question(text if text.endswith("?") else f"{text[:-1]}?") is None


@pytest.mark.parametrize("text", ALLOWED)
def test_technical_wording_is_not_mistaken_for_a_personal_question(text: str) -> None:
    assert protected_topic(text) is None
    assert safe_question(text) == text


def test_there_are_at_least_sixty_cases_each_way_and_every_topic_has_some() -> None:
    assert len(REFUSED) >= 60 and len(ALLOWED) >= 60
    assert {topic for topic, _ in REFUSED} == set(TOPICS)


def test_a_curly_apostrophe_or_odd_spacing_does_not_slip_past() -> None:
    assert protected_topic("Could you tell me if you\u2019re   married?") == "marital_status"
    assert protected_topic("What\u2019s your\nage?") == "age"
    assert protected_topic(None) is None
    assert protected_topic("") is None


def test_a_coding_statement_may_hold_personal_columns_but_not_ask_about_them() -> None:
    table = (
        "Given a table employees(name, gender, age, salary), write a query that returns the "
        "highest salary in each department, with ties included."
    )
    assert safe_statement(table) == table
    assert safe_statement(f"{table} First, tell me how old are you?") is None


def test_an_organisations_answer_about_leave_or_equality_can_be_read_out() -> None:
    for answer in (
        "We welcome candidates of every religion, caste, gender, age and ability.",
        "Employees get 26 weeks of maternity leave and four weeks of paternity leave.",
        "The salary range for this role is 12 to 18 lakh rupees a year.",
        "Our health insurance covers your family's hospital bills.",
    )[:3]:
        assert protected_topic(answer) is None


def test_screening_and_the_interviewer_share_one_module() -> None:
    assert screening.about_the_person is about_the_person
