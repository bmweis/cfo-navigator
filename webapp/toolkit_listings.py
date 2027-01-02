"""What the site says about the six tools in the public finance-toolkit repo.

One entry per tool, in the order the "Steal these" cards show them. The card on
/tools and the tool's own page at /tools/toolkit/{slug}/about both read from
here, so a tool is described once. Every fact comes from that tool's README in
bmweis/finance-toolkit: when one changes there, change it here.

Plain text only. webapp/app.py escapes it on the way out."""
from typing import NamedTuple


class ToolkitTool(NamedTuple):
    slug: str
    name: str
    question: str          # the question it answers, in the reader's words
    card: str              # one or two sentences for the card
    folder: str            # its folder in the repo
    demo: bool             # True when /tools/toolkit/{slug} runs it live
    kind: str
    works_with: str
    made_of: str
    what: tuple            # paragraphs
    who: str
    goes_in: tuple
    comes_out: tuple
    start: tuple           # first steps, in order
    limits: tuple
    credits: str
    shot_alt: str
    shot_caption: str


_PAGE = "Page and workbook"
_PLUGIN = "Claude plugin"
_BROWSER = "Excel, plus Chrome, Edge, Safari or Firefox"
_CLAUDE = "The Claude app or Claude Code"


def _install(first_ask: str) -> tuple:
    return (
        "In the Claude app, open Customize, then Plugins, then Add.",
        "Choose Add marketplace, type bmweis/finance-toolkit and pick this one.",
        first_ask,
        "Can’t install plugins at work? Open any SKILL.md in the folder and paste its text into a chat.",
    )


TOOLS = (
    ToolkitTool(
        slug="financial-model-explorer",
        name="Financial model explorer",
        question="Which number moves everything else?",
        card="Click any number to see what feeds it and who owns it. Start with the sample, then load yours.",
        folder="pages/financial-model-explorer",
        demo=True,
        kind=_PAGE,
        works_with=_BROWSER,
        made_of="One web page and a starter Excel model",
        what=(
            "A forecast meeting stalls when nobody can trace a number. This puts the whole model on one page. "
            "Click any number to see how it works, what feeds it and who owns it, with the forecast next to the board plan.",
            "The workbook does the math. The page explains it.",
        ),
        who="Anyone who has to explain a forecast: a CFO before a board meeting, an FP&A lead, a department head who owns a driver.",
        goes_in=(
            "The starter workbook, with your drivers and headcount typed in.",
            "Or a model you already have, mapped to the same layout. Claude can do the mapping.",
        ),
        comes_out=(
            "The plan, the driver tree, revenue, people and cost, cash and the full statement, all clickable.",
            "The gap to board plan on the numbers that matter.",
        ),
        start=(
            "Press Try it and click around the sample.",
            "Get the starter workbook from GitHub. Fill in Drivers and Headcount.",
            "Fix anything on Checks that isn’t 0, save it, then press Load your model.",
        ),
        limits=(
            "A model you already have needs mapping first. Check that the yearly totals match before you share it.",
            "Nothing is saved. Close the tab and your file is gone.",
            "It’s a planning tool, not financial advice.",
        ),
        credits="",
        shot_alt="The explorer’s plan view: eight headline numbers with the gap to plan, and two charts that walk "
                 "from revenue to Operating EBITDA and from opening to ending cash.",
        shot_caption="The plan view, on sample data.",
    ),
    ToolkitTool(
        slug="sales-pipeline-dashboard",
        name="Sales pipeline dashboard",
        question="Do we have enough pipeline to hit plan?",
        card="One list of deals shows what closed, what covers the plan and what slipped this week.",
        folder="pages/sales-pipeline-dashboard",
        demo=True,
        kind=_PAGE,
        works_with=_BROWSER + ", and an export from any CRM",
        made_of="One web page and an Excel workbook",
        what=(
            "One list of deals, three views: what closed, whether the pipeline covers the plan, and what moved this week.",
            "It’s the same export and the same paste every week, so the meeting starts on the deals and not on whose number is right.",
        ),
        who="Finance and sales leaders who run a weekly pipeline or forecast review.",
        goes_in=(
            "This year’s and last year’s deals, pasted from a CRM export.",
            "Your plan, team and settings, filled in once.",
        ),
        comes_out=(
            "Closed won, coverage and forecast by quarter, against plan.",
            "What slipped since last week, deal by deal.",
        ),
        start=(
            "Press Try it and open each of the three views.",
            "Get the workbook from GitHub. Fill in Settings, Plan and Team, then paste your deals.",
            "Fix anything on Checks that isn’t 0, save it, then press Load your deals.",
        ),
        limits=(
            "Up to 999 deals, and calendar years only.",
            "Your deal types have to match five: New logo, Cross-sell, Upsell, Renewal and Churn.",
            "To see what slipped, you need last week’s close dates. Keep last week’s copy.",
        ),
        credits="",
        shot_alt="The pipeline snapshot: plan, closed won, open pipeline and coverage for each quarter, under the headline "
                 "“Q4 needs $210K more, and Commit covers it”.",
        shot_caption="The Snapshot view, on sample data.",
    ),
    ToolkitTool(
        slug="commission-calculator",
        name="Commission calculator",
        question="How did you get to that number?",
        card="Commissions to the cent, with a statement that shows each rep the math.",
        folder="pages/commission-calculator",
        demo=True,
        kind=_PAGE,
        works_with=_BROWSER,
        made_of="One web page, an Excel workbook and the monthly steps as a Claude skill",
        what=(
            "A workbook that works out commissions and bonuses to the cent, and a page that shows each person how they got there.",
            "When a rep asks about a number, the deals, the rate and the approvals are one click away.",
        ),
        who="Whoever runs commissions, the managers who approve them and the people who get paid.",
        goes_in=(
            "Your rates, targets, bonuses and people.",
            "The year’s deals and meetings.",
        ),
        comes_out=(
            "A statement for each person, with the math behind it.",
            "Approvals, a what-if simulator, and payroll and accrual files.",
        ),
        start=(
            "Press Try it, then pick a person under View as to see what a rep sees.",
            "Get the workbook from GitHub. Replace the blue cells on Rates, People, Deals and Meetings.",
            "Fix anything on Checks that isn’t 0, save it, then press Load your workbook.",
        ),
        limits=(
            "20 people, 399 deals and 1,499 meetings a year.",
            "The page saves nothing, so approvals disappear when the tab closes. Real sign-offs need a version with logins.",
            "Commission law varies by country and state. Have counsel read your plans, and check the first month "
            "against your old method before you pay anyone.",
        ),
        credits="Most of the sample plan follows common practice in the ICONIQ Growth and Bridge Group sales comp studies.",
        shot_alt="One rep’s commission page: a month waiting for approval, a statement with each part of the total, "
                 "and a bonus that has been earned.",
        shot_caption="What one rep sees. The rep is made up, and so is the money.",
    ),
    ToolkitTool(
        slug="finance-review",
        name="Finance review",
        question="Would you sign this budget?",
        card="Eleven skills that check a model, a plan or a decision. They read your file and never change it.",
        folder="plugins/finance-review",
        demo=False,
        kind=_PLUGIN,
        works_with=_CLAUDE,
        made_of="Eleven readable skills and a few scripts",
        what=(
            "Eleven small skills, one job each, in four families: check an edit, review a model, test a plan or a decision, "
            "and prep for the board.",
            "Rank the drivers once, then argue about the few that matter.",
        ),
        who="Anyone about to send, sign or defend a number.",
        goes_in=(
            "A spreadsheet: a model, a budget or a forecast.",
            "A question in plain words, like “What do you need to believe?”",
        ),
        comes_out=(
            "A clickable map of the model, a scorecard and what to fix.",
            "Every driver ranked by impact, and the few beliefs a target rests on.",
            "For a budget, six checks with cash first. For a decision: do it, change its shape, or stop.",
        ),
        start=_install("Attach a spreadsheet and ask, “Which drivers matter in this model?”"),
        limits=(
            "It’s read-only. No skill edits a model, a plan or a deck.",
            "Ranking the drivers needs LibreOffice where Claude runs code. It tests a copy.",
            "Peer numbers come from the benchmark library behind this site, and I give out access one person at a time. "
            "Without it, those tests read “Not run” and the rest still works.",
        ),
        credits="Ideas from CJ Gustafson at Mostly Metrics, OnlyCFO and Hemrock.",
        shot_alt="A model review: an overall verdict, a scorecard and a map of the model’s tabs.",
        shot_caption="The review of my own sample model.",
    ),
    ToolkitTool(
        slug="financial-model-builder",
        name="Financial model builder",
        question="New model, or stuck with an old one?",
        card="Instructions, standards and templates so Claude can run the model you have or build a new one.",
        folder="plugins/financial-model-builder",
        demo=False,
        kind=_PLUGIN,
        works_with=_CLAUDE,
        made_of="Five skills, plus instructions, standards and templates for a Claude Project",
        what=(
            "It gets Claude to treat a model the way you’d want a new hire to: read it all first, write down how it works, "
            "then fix one thing at a time and ask before each one.",
            "Use it to take over a model you inherited, roll it forward each month or build a new one.",
        ),
        who="Finance teams that live in one operating model, and whoever just inherited it.",
        goes_in=(
            "The model you have, or the question a new one has to answer.",
            "Each month, actuals from a closed ledger.",
        ),
        comes_out=(
            "A map of the model: its tabs, its drivers, who owns each one and where it came from.",
            "The first three fixes, ranked by what could change a decision.",
            "A one-page driver review each month.",
        ),
        start=_install("Attach your workbook and ask, “Take on my operating model.”"),
        limits=(
            "There’s no model in the box. It runs yours, or builds one with you.",
            "To review a model or test a number, add Finance review. It has the scripts for both.",
            "Nothing here connects to an outside system.",
        ),
        credits="",
        shot_alt="The Drivers tab of a sample operating model: each input with its value for three years, its owner "
                 "and a note on where it comes from.",
        shot_caption="The Drivers tab of my sample model. Every input has an owner and a source, which is what this asks of yours.",
    ),
    ToolkitTool(
        slug="deal-desk",
        name="Virtual deal desk",
        question="Is this contract safe to send?",
        card="It drafts contracts, reviews redlines and checks closed deals against the signed paper. "
             "A person still makes the call.",
        folder="plugins/deal-desk",
        demo=False,
        kind=_PLUGIN,
        works_with=_CLAUDE + ", with Google Docs or Word",
        made_of="Eight skills that read your rules every time they run",
        what=(
            "It prices a deal, drafts the paper, rates every customer change green, yellow or red, and checks closed deals "
            "against what was signed.",
            "In the sample redline, the customer also made two changes without tracking them, and one takes $450 off the price. "
            "It flags both.",
        ),
        who="Finance leads who approve contracts, and the sales and customer success teams waiting on them.",
        goes_in=(
            "15 to 20 contracts you’ve already negotiated. It proposes your standards from those, with the evidence.",
            "Your templates, with the blanks in [BRACKETS].",
        ),
        comes_out=(
            "Up to four priced options, who has to approve, and a draft from your template.",
            "Every customer change rated, with counter-language ready to send.",
            "A list of closed deals that don’t match the signed contract.",
        ),
        start=_install("Set up the project docs first. The skills stop if they can’t find them."),
        limits=(
            "A person approves. Nothing is written to your CRM without a yes.",
            "Filling in a template automatically works in Google Docs only.",
            "It isn’t legal advice, and it doesn’t replace your lawyer.",
        ),
        credits="",
        shot_alt="A sample services agreement with a customer’s tracked changes: 60 days to pay in place of 30, "
                 "and 24 hours to report a security incident in place of 72.",
        shot_caption="A customer’s redline on a made-up agreement.",
    ),
)

BY_SLUG = {tool.slug: tool for tool in TOOLS}
