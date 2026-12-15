# Rakesh Doc Intel — 3½-minute speaking script

**Rakesh Dammalapati**  
AI Engineering Apprenticeship · Incident-Trawlers · 15 December 2026

[Open the team presentation at slide 15](https://docs.google.com/presentation/d/19Ng9SmVVxfsCVEjfosAhxOGAERBWAgDYCdmJ1CEBHvA/edit?slide=id.RakeshDocIntel5#slide=id.RakeshDocIntel5)

## Slide 15 — A 47-minute outage. Can we claim a credit?

**0:00–0:30 · 30 seconds**

So far, you’ve seen how our team has used the shared agent framework to investigate incidents and answer business questions.

My workflow looks at what happens after an incident has been resolved.

Imagine a hosting provider goes down for 47 minutes. How do we know whether we’re entitled to any compensation?

Normally, someone would have to manually go through incident reports, contracts and invoices to figure that out.

That’s the problem I’ve tried to solve with my workflow, which I’ve called Rakesh Doc Intel.

*Transition*

Let me show you how it works.

## Slide 16 — How Doc Intel connects three documents

**0:30–1:25 · 55 seconds**

I’ve built my workflow on top of the same FastAPI and LangGraph framework that the rest of the team has been using.

My workflow has five dedicated tools, which I’ve grouped into three stages here.

The first stage is reading the documents. The agent looks inside a dedicated folder and reads different file formats, including PDFs, Word documents and image files. I’ve also added OCR support for scanned documents.

The second stage is classification and extraction. Claude identifies what type of document it’s looking at and extracts the relevant information.

For example, if it’s an invoice, it extracts the vendor, amount and billing period.

I use Pydantic to validate that information.

Finally, Python handles the financial calculations, and Claude brings everything together into a report with findings and recommended actions.

*Transition*

Now, let’s look at an example of what it actually produced.

## Slide 17 — The outage put uptime below 99.9%

**1:25–2:35 · 70 seconds**

For this example, I created some synthetic documents and ran them through the workflow using Claude.

We have a hosting provider called NimbusHost, and the incident report tells us that their service was unavailable for **47 minutes**.

The agent then reads the contract and identifies that the provider is supposed to guarantee **99.9% uptime**.

Now, in a 30-day month, they’re allowed just over 43 minutes of downtime.

We’ve already exceeded that with our 47-minute outage.

The agent then looks at the invoice. The total invoice is £5,400, but £600 of that is for premium support.

According to the contract, compensation only applies to the hosting fee, which is **£4,800**.

So, applying the 10% service credit gives us **£480**.

What’s interesting here is that the agent also identified that the contract had a start date but no end date.

So it flagged that for human review and marked the £480 as a provisional credit.

That was an important part of the design for me, because I wanted the agent to recognise when it didn’t have enough information to make a final decision.

*Transition*

That brings me to how I tested the workflow.

## Slide 18 — What I checked before trusting the report

**2:35–3:30 · 55 seconds**

One of our team requirements was that each workflow should work independently while sharing the same core application.

So I tested whether my workflow could run with the other workflows removed, and it passed.

I also tested whether the agent could access files outside its dedicated folder or use tools belonging to other workflows. Those requests were blocked.

In total, **all 25 of my Doc Intel tests passed in Docker**, with networking disabled.

My biggest learning from this project was understanding where to use AI and where to use traditional programming.

Claude is really useful for understanding documents and connecting information across them.

Python gives me predictable and testable calculations.

And human review is still important when information is missing.

Going forward, I’d like to test this against a wider range of contracts and real-world document formats.

Thank you.

---

## Quick memory guide

| Slide | Cue |
| --- | --- |
| 15 — Problem | An outage happened. Can we claim a credit? |
| 16 — Solution | Five tools to read, extract, validate, calculate and report. |
| 17 — Business value | 47 minutes, 99.9% uptime target, £4,800 hosting fee, £480 provisional credit. |
| 18 — Engineering | Isolation, 25 tests, AI reasoning, Python calculations and human review. |

## Likely questions from assessors

### Why did you use LangGraph?

We used LangGraph to manage the agent’s state and control the interaction between Claude and its tools. It allows the agent to make multiple tool calls and build up information throughout the workflow.

### Why did you use Pydantic?

Because an LLM can return inconsistent information. Pydantic helps me check that the extracted data follows the structure and data types I’m expecting.

### Why didn’t you let Claude calculate the compensation?

Financial calculations need to be predictable and repeatable. By putting them into Python, I can write unit tests and verify the results independently.

### What is LangSmith doing in your project?

LangSmith provides observability. When enabled, it allows us to trace the agent’s execution, inspect tool calls, investigate failures and monitor token usage and costs.

### What would you improve next?

I’d introduce an evaluation dataset in LangSmith to measure extraction accuracy, test more complex documents and explore integrations with Google Drive or SharePoint.
