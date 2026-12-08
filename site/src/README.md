# Frugal Setup for GitHub Copilot

<p class="lede">Frugal Setup brings spec-driven development (SDD) to GitHub Copilot, for new projects and for code that exists. With it, Copilot builds quality, complete software on a low-cost model. Every requirement in the spec gets a test, and a script says the work is done only when they all pass.</p>

<figure class="dg">
<p class="dg-title">Credits per build, same PRD, same tests passed</p>
<div class="dg-bars">
<div class="dg-bar do"><span class="label">GPT-6 Luna</span><span class="track range"><span class="fill lo" style="width: 3.0%"></span><span class="fill hi" style="width: 1.6%"></span></span><span class="val">1.4 to 2.1</span></div>
<div class="dg-bar dont"><span class="label">Claude Sonnet 5.5</span><span class="track range"><span class="fill lo" style="width: 54.3%"></span><span class="fill hi" style="width: 45.7%"></span></span><span class="val">25 to 46</span></div>
</div>
<figcaption class="dg-note">Each model built the same PRD several times in Copilot CLI. Each build was checked with 227 acceptance tests that the agent never saw, and Luna passed all of them in 11 of 12 builds. Each bar spans the median credits per build over several test rounds.</figcaption>
</figure>

## What it is

Frugal Setup is a simple meta harness for GitHub Copilot. Copilot's own harness is the agent loop that VS Code and Copilot CLI run. It sends your request to the model, runs the tools the model asks for, and repeats until the model stops. Frugal Setup works inside that loop. It gives the loop the steps of each stage and decides when the work counts as done. The `frugal` plugin holds four parts:

<div class="dg-grid">
  <div class="dg-box do"><b>Four short rules</b><small>Sent with every request, about 320 tokens: stay on the chat's model, reply in your language, ask before guessing at a bug, and comment only what the code can't say.</small></div>
  <div class="dg-box do"><b>Eight skills you type</b><small><code>/prd-author</code>, <code>/adr</code>, <code>/prd-to-release</code>, <code>/tighten-tests</code>, <code>/review-change</code>, <code>/fix-bug</code>, <code>/change</code>, <code>/release-docs</code>. No cost until you type one.</small></div>
  <div class="dg-box do"><b>Checks with no model call</b><small>Scripts decide when the work is done: every requirement has a passing test, every quoted text is in the build, and no test was lost.</small></div>
  <div class="dg-box do"><b>A shell guard</b><small>Stops catastrophic commands and makes risky ones ask first. It never approves a command for you.</small></div>
</div>

<figure class="dg">
<p class="dg-title">Where Frugal Setup sits, in one build stage</p>
<div class="dg-grid layers">
  <div class="dg-box"><b>You</b><small>Type the skill of the stage</small></div>
  <div class="dg-box do"><b>Frugal Setup</b><small>The meta harness: the skill's steps, the rules and the checks</small></div>
  <div class="dg-box"><b>Copilot's harness</b><small>The agent loop in VS Code or Copilot CLI</small></div>
  <div class="dg-box"><b>The model</b><small>GPT-6 Luna, Medium effort</small></div>
</div>
<ol class="dg-steps">
<li><span>You type <code>/prd-to-release Build Splitbill from docs/PRD.md.</code></span></li>
<li><span>The skill gives the loop its steps: ask the open questions, write one test per requirement and lock the tests, then write the smallest code that passes them.</span></li>
<li><span>The loop runs each step on GPT-6 Luna, with the permissions you allow.</span></li>
<li><span><code>trace.py check --run</code>, a script with no model call, checks that every requirement has a passing test and that the texts the PRD quotes are in the code.</span></li>
<li><span>The reply starts with what the script found: <code>Done: 9/9 requirements</code> or <code>NOT DONE: FR-7 (reason)</code>.</span></li>
</ol>
</figure>

## Why Frugal Setup

### Quality, complete software on a low-cost model

A build is done when every requirement in the spec has a test that names it and the tests pass. A requirement the agent skipped shows up as `NOT DONE`. On one PRD, GPT-6 Luna passed all 227 hidden acceptance tests in 11 of 12 builds, at 1.4 to 2.1 credits a build. Claude Sonnet 5.5 needed 25 to 46 credits for the same PRD. After a build, one `/tighten-tests` request raised the share of planted faults that the tests caught from about two thirds to about 85%, for about 2 credits.

### Spec-driven, greenfield and brownfield

For a new project (greenfield), `/prd-author` turns an idea, a brief or a functional specification (FSD) into a product requirements document (PRD). It asks its questions first, then writes each requirement with an ID and an example that a test can copy. `/prd-to-release` builds from it, tests first. In code that exists (brownfield), `/change`, `/fix-bug` and `/review-change` need no PRD. Each change starts with a test that fails without it, and `change.py check` fails if a test was lost or skipped. When a bug report leaves out a fact, the agent asks one question before it edits: that fixed 13 of 20 thin reports, against 6 of 20 without it.

### Simple and non-opinionated

The `frugal` plugin adds four short rules to each request, and its eight skills cost nothing until you type one. It doesn't tell you how to work: your process, roles, language, framework, architecture and backlog tool stay as they are. A project on GitHub Spec Kit or OpenSpec keeps its workflow ([FAQ](faq.md)). Frugal Setup holds you to two things: few credits, and a passing test for every requirement. Commit one settings file and the whole team works the same way ([Install, step 4](install.md#4-set-up-a-project-for-the-team)).

### Waterfall or agile

Spec-driven does not mean the whole spec comes first. Write the spec for the next increment, build it, then add the next sprint's stories to the same PRD. A story with its acceptance criteria becomes a requirement with an ID and an example, and it can keep the ID your backlog gave it ([User stories](workflow.md#user-stories)). The tests of earlier sprints stay locked and run with every check. [Working in sprints](workflow.md#working-in-sprints) shows the steps; use over several sprints is not measured.

## What changes in Copilot

| | Out of the box | With Frugal Setup |
| --- | --- | --- |
| Model | The organization's default, often a premium model | GPT-6 Luna, which cost 10 to 20 times less for the same short reply |
| Before the build | The agent fills the gaps in your prompt itself | One list of questions, each with a recommended answer |
| Tests | Written by the agent, after the code | Written first, named after the requirement IDs, locked |
| Done | When the agent says so | When every requirement has a passing test |
| Long work | One long chat that re-sends its whole history | One chat per stage; the state lives in files |

## Start here

<ol class="dg-steps">
<li><span><b><a href="install.html">Install</a></b> the <code>frugal</code> plugin: a link in VS Code, or two commands in Copilot CLI.</span></li>
<li><span><b><a href="every-chat.html">Set up each chat</a></b>: pick GPT-6 Luna before the first message.</span></li>
<li><span><b>Type the slash command</b> of the stage you are at (see <a href="workflow.html">the workflow</a>).</span></li>
</ol>

For a quick question or a one-line edit, a plain chat on a low-cost model is enough.

The numbers in this guide were measured with Copilot CLI and VS Code from October to December 2026. Models and prices change, so [check your own credits](every-chat.md#see-what-a-chat-cost).
