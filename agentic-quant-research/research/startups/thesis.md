# Where value sits in agentic AI for quant and investment research (December 2026)

This note draws only on the fact-checked records in [landscape.md](landscape.md) and [landscape.json](landscape.json). Facts are linked to their sources. Where a number is company-reported, unverified or contested, the note says so. Opinions and inferences are marked as such. One limit matters a lot: the verifier passes could not re-read most press articles, so funding and performance figures for many private firms rest on first-pass search summaries. A disclosure: this note was written by an Anthropic model, and Anthropic is one of the vendors in the map.

## 1. Market map

Seven layers, from closest to the money to furthest away:

1. **Funds that run money with agents.** These are incumbents' internal programs ([Bridgewater AIA Labs](https://www.bridgewater.com/aia-labs), [Man Group's AlphaGPT](https://www.bloomberg.com/news/articles/2025-07-10/man-group-says-agentic-ai-is-now-devising-quant-trading-signals), Balyasny, Two Sigma, Citadel) plus a few AI-native managers ([Numerai](https://hedgeweek.com/news/numerai-aum-surges-towards-1bn-as-ai-hedge-fund-prepares-soft-close), Baiont, Minotaur, Intelligent Alpha). Every incumbent keeps a human gate. At Man, each agent-made signal goes to the same Investment Committee as a human one.
2. **Workflow apps for analysts and bankers.** Rogo, AlphaSense, Hebbia, Model ML, Finster, Samaya, Brightwave, LinqAlpha, Reflexivity and Boosted.ai. This layer drew the 2026 mega-rounds: [Rogo $400M at $3.75B](https://news.bgov.com/private-equity/ex-junior-bankers-ai-startup-leaps-to-3-75-billion-valuation), [AlphaSense $350M at $7.5B](https://www.alpha-sense.com/press/alphasense-raises-350m-at-7-5b-valuation-and-surpasses-600m-in-annual-recurring-revenue/) and [Model ML $250M at $1.5B](https://www.generalatlantic.com/media-article/model-ml-raises-250-million-at-1-5-billion-valuation-18-months-after-launching-from-stealth/).
3. **Model vendors' finance programs.** [Anthropic's ten finance agent templates](https://www.anthropic.com/news/finance-agents) (5 May 2026), [ChatGPT for Financial Services](https://openai.com/index/introducing-chatgpt-financial-services/), [Perplexity's finance Computer](https://perplexity.ai/hub/blog/computer-for-professional-finance), and Microsoft, which absorbed [Fintool](https://www.neowin.net/news/microsoft-acquires-fintool-to-supercharge-excel-with-financial-ai-agents/) into Office.
4. **Data and entitlements.** Incumbents (FactSet, S&P/Kensho, LSEG, Bloomberg) and specialists (Daloopa, Databento, Bigdata.com, Quartr, Carbon Arc, Fiscal.ai, Massive, Financial Datasets). Almost all now ship an MCP endpoint.
5. **Execution.** [Alpaca](https://businesswire.com/news/home/20260114169086/en/Alpaca-Raises-150-Million-at-a-1.15B-Valuation-to-Build-the-Global-Standard-for-Brokerage-Infrastructure) ($150M at $1.15B, Jan 2026), [QuantConnect](https://github.com/QuantConnect/mcp-server), [Public.com](https://github.com/PublicDotCom/publicdotcom-mcp-server), and the agent toolkits from Kraken, OKX, Binance, Bitget, Bybit and Gate.
6. **Evaluation and governance.** [Vals AI](https://www.vals.ai/benchmarks/finance_agent) ($40M at $400M), Mercor's APEX-Agents, Patronus, [Norm Ai](https://www.lawnext.com/2025/11/norm-ai-raises-50-million-from-blackstone-launches-ai-native-law-firm.html) ($120M at $1.2B), ValidMind, Hadrius and the [FINOS risk catalogue](https://github.com/finos/ai-governance-framework/tree/main/docs/_risks).
7. **Open research loops.** [Microsoft RD-Agent(Q) and Qlib](https://github.com/microsoft/RD-Agent), [TradingAgents](https://github.com/TauricResearch/TradingAgents) (126.1k stars), virattt's ai-hedge-fund and Dexter, AI4Finance, and [Vibe-Trading](https://github.com/HKUDS/Vibe-Trading). None of these has disclosed funding.

The money follows a clear pattern. Large 2026 rounds went to banker-workflow apps and to licensed or regulated infrastructure: Databento ($97M, then [$100M at $1.1B](https://databento.com/blog/series-c)), Alpaca, Norm Ai and Daloopa ($47M). Pure "AI finds alpha" startups raised seed money at most. The three such YC companies in the first pass (KelAI, Event Horizon Labs, Standard Signal) could not be confirmed in the verifier pass at all, which is why they are excluded from the landscape tables.

## 2. Where value accrues

**Data rights.** What stays scarce is the right to redistribute content, not access to it. Each connector now shows up inside every assistant: Daloopa is in Claude, ChatGPT, Perplexity, Rogo and Gemini. So the connector itself no longer sets a vendor apart. The entitlement behind it still does. Three signs point the same way. FactSet reported more than 650 clients in MCP contracts or trials by its fiscal year-end (company statement; see the FactSet row). Bigdata.com now licenses premium content to agents per token. Carbon Arc sells alternative data by consumption. Trading firms are also investing in their own suppliers: Squarepoint in Daloopa, HRT Ventures and Bloomberg Beta in Vals, DRW and Fitch in Databento, Point72 Ventures in ValidMind.

**Distribution.** Rogo reports more than $100M ARR (company statement), mostly from bank seats. Microsoft turned a six-person equity-research startup into an Excel feature. Bloomberg says more than a third of Terminal subscribers use ASKB. In my reading, whoever owns the analyst's daily surface (the Terminal, Office or a chat assistant) keeps the relationship. Vertical apps survive by fitting each firm's house format and data.

**Evaluation.** Independent measurement is thin, and buyers need it. The best model on Vals' Finance Agent v2.1 scored 67.85% (19 Oct 2026). Anthropic's own page cites 64.37% for an earlier model. Mercor reported 27.3% on its banking tasks at launch. Both leading evaluators are paid by the parties they score, or sell data to them. That leaves room for an evaluator paid only by buyers.

**Execution.** Brokers and exchanges give away agent tooling to attract order flow. The business is the licence, clearing and custody, which are capital and regulatory barriers, not software. QuantConnect shows the one clean monetization point found: its remote MCP needs a paid agent node, so agent access is sold as compute.

## 3. What frontier models commoditize

- **The hypothesis-to-code-to-backtest loop.** It is free in RD-Agent (authors report runs at under $10), bundled into Mia, and described in more than twenty open 2025-26 papers that follow [Alpha-GPT](https://arxiv.org/pdf/2308.00016).
- **Natural-language-to-strategy for retail.** Composer was bought by SoFi, and its agent MCP route appears abandoned. Reuters reported that Robinhood said it would let customers deploy agents.
- **Connectors and venue access.** Kraken exposes 155 MCP tools, OKX 174 (by its own headline count) and Bybit 404. Independent toolkits are being archived: [Polymarket's official agent framework](https://github.com/Polymarket/agents) on 11 May 2026, and [GOAT](https://github.com/goat-sdk/goat).
- **Document Q&A and first-draft decks.** Anthropic, OpenAI and Microsoft ship templates for these.
- **The model choice itself.** In the [DX production study](https://scispace.com/papers/what-llm-trading-agents-actually-do-in-production-a-six-0x44bkgjkg32), frontier models were statistically indistinguishable on decision quality. Harness changes, by contrast, cut fabricated sell rules from 57% to 3%. The operating layer around the model mattered more than which model it was.

## 4. Why autonomous-alpha startups struggle

**Capacity.** Alpha that works is small. Numerai, the most credible crowd-to-fund model, plans to soft-close its fund at $1bn (company-reported). A startup selling an "alpha engine" runs into the same limit: every customer who trades its signals dilutes them for the others.

**Proof.** The evidence is weak or negative.
- An [NBER digest (Sept 2026)](https://www.nber.org/digest/202609/artificial-intelligence-and-hedge-fund-investing) finds that AI-driven funds beat other funds by about 50 bp a month before 2017, with no distinguishable difference since.
- Bridgewater's AI fund reportedly returned 11.9% in 2025 against roughly 33-34% for its human-run flagship (anonymous sources).
- In [Prediction Arena](https://scispace.com/papers/prediction-arena-benchmarking-ai-models-on-real-world-v095zlyom0xh), all six live models lost money on Kalshi.
- The DXAP fleet trailed a retail benchmark.
- A [TradingAgents replication](https://scispace.com/papers/reproducibility-in-the-tradingagents-framework-do9ogzwliucr) underperformed buy-and-hold.
- Nof1's two-week seasons on $10,000 per model are too short to show skill.

A believable record takes years. A seed round lasts about eighteen months.

**Adverse selection of customers** (inference). The funds best placed to judge an outside research agent are building their own: Man, Balyasny, Two Sigma and Bridgewater. They also refuse to show proprietary data to a vendor. The funds willing to buy are the ones least able to tell real signals from overfit ones. That produces churn and reputational risk for the vendor. Selling to retail is worse still, because the losses land on users. Manual front-end traders on Hyperliquid lost [$1.11 billion](https://scispace.com/papers/who-loses-and-why-market-microstructure-of-perpetual-futures-fbm6icn38dbs) between March 2025 and June 2026.

**Leakage in demos.** LLMs have read the future that a backtest pretends not to know. [The Alpha Illusion](https://scispace.com/papers/the-alpha-illusion-reported-alpha-from-llm-trading-agents-kzixlu0vwwpq) argues that reported alpha from LLM trading agents "should not be treated as deployment evidence". Two Sigma warns that agents make huge numbers of backtests cheap, which worsens overfitting. A 2026 paper on WorldQuant BRAIN notes that search against a fixed scorer overfits whatever the scorer cannot penalize. A demo Sharpe of 3, like Standard Signal's self-reported figure, is therefore close to uninformative.

## 5. Regulatory posture

I did not read any regulator's own text, so this section relies on secondary sources.

- In the US, SR 26-2 and OCC Bulletin 2026-13 (17 Apr 2026) replaced SR 11-7. Per commentary summarized in the research pass, the OCC version puts generative and agentic AI outside the formal model definition. That removes a compliance trigger, but the risk stays with the firm deploying the agent.
- US "AI-washing" enforcement runs through existing securities law, with penalties cited [up to $225,000](https://scispace.com/papers/ai-washing-rmszybavn70e). The same article cites EU AI Act penalties up to EUR 35M or 7% of global turnover.
- A secondary source refers to an [ESMA 2025 warning](https://scispace.com/papers/the-demands-of-financial-education-in-the-face-of-the-5auqkjowfk5v) on AI-driven investment tools.
- Vendors push liability onto users. Bitget: "You are solely responsible for any orders your AI agent places." Polymarket bars US persons, including through agents.
- Coinbase AgentKit has no spend caps. Public.com is the opposite case: it enforces caps on the server side.
- The [Journal of Portfolio Management](https://scispace.com/papers/agentic-ai-in-finance-emerging-risks-and-the-regulatory-gap-7r356n8xtxt8) finds that "fully autonomous use remains rare".

My expectation is that regulation will reach agents through marketing claims and supervision duties well before it produces any rule specific to agents.

## 6. Eight whitespace opportunities for a student founder or researcher

These are inferences from the gaps in the landscape. They are not sourced market sizes. "First 10 customers" describes who to approach, not existing buyers.

**Update, 12 December 2026: all eight were tested afterwards, and none held up as a startup.** Openings 1 to 4 were checked as part of a wider ranking of startup ideas; openings 5 to 8 each got a research pass and a separate red-team pass. The same two things kept happening: the product already exists, free or funded, or the buyer will not pay an unknown outsider. The detailed evidence is kept outside this repository.

- **1 and 2 (leakage audit, hypothesis ledger): dead as a company.** In-loop trial counting and look-ahead checks are already sold ([VARRD](https://raw.githubusercontent.com/varrdinc/varrd/HEAD/README.md)) and available in open-source tools, and a report signed on the user's own machine proves little to a third party. At most an open-source credibility project.
- **3 (pre-trade control proxy): a feature, not a company.** It was not red-teamed, but three independent checks reached the same view: brokers and platforms are adding native agent limits, and open-source proxies exist.
- **4 (buyer-paid evaluation): weak.** The checker's view was that the buyers are secretive, build in-house and have no budget line for it.
- **5 (metering gateway): dead.** [viaNexus](https://vianexus.com/financial-data-mcp-server/) and [Dataline](https://aiweekly.co/alerts/dataline-raises-106m-to-expand-ai-agent-data-marketplace) already do this, [FactSet and Carbon Arc](https://finviz.com/news/420360/factset-integrates-alternative-data-and-expands-ai-ecosystem-through-partnership-with-carbon-arc) bring more than 60 alternative-data providers into one ecosystem, and per-call billing is free in several platforms. That fires the kill criterion written below.
- **6 (crowding monitor): dead.** Numerai already returns a free pre-submission diagnostic that an outsider cannot match, and Quantpedia sells a uniqueness score against its strategy library.
- **7 (trace observability): dead.** Free tools already diagnose trading agents from their traces, and the platforms named as first customers build their own monitoring.
- **8 (paper replication): dead.** Papers With Backtest says it has recoded 5,042 published strategies and sells access, with data, for $300 a year.

The eight openings are left below as first written, as a record of the inference. Read them as research or open-source project ideas, not as startup openings.

**1. Leakage audit for LLM backtests.**
- Why now: no vendor in the map markets protection against look-ahead from training data, while papers keep reporting agent alpha.
- Wedge: an open benchmark plus a paid "contamination report" that re-runs a strategy with models whose knowledge cutoffs fall before and after the test window.
- First 10 customers: authors of agent-trading papers, QuantConnect power users, two emerging managers deciding whether to buy a research vendor, and Numerai or CrunchDAO contributors.
- Kill criterion: on a public benchmark, the before/after-cutoff gap does not change strategy rankings, or nobody pays for a second report.

**2. Hypothesis ledger with multiple-testing correction.**
- Why now: Two Sigma and Man both name overfitting as the bottleneck, and agents run thousands of trials.
- Wedge: middleware that logs every agent-run backtest and reports deflated Sharpe ratios and the trial count to an investment committee.
- First 10 customers: emerging quant managers ($250M-$5B AUM, the band Multiplier targets), prop desks, and university investment labs.
- Kill criterion: five committee-level interviews say their existing process already covers this, and nobody runs a pilot.

**3. Pre-trade control proxy for agent order flow.**
- Why now: execution toolkits differ widely on safeguards. AgentKit has none, Kraken has no confirmation step, and Public.com enforces caps on the server. FINOS lists agent authorization bypass as a risk.
- Wedge: an MCP proxy in front of several brokers that enforces caps, allowlists and approvals, and keeps an audit log.
- First 10 customers: RIAs and small funds using Alpaca or Public MCP, crypto funds running Hummingbot or Condor, and compliance buyers of the kind Hadrius serves.
- Kill criterion: within six months the major brokers ship equivalent native controls.

**4. Buyer-paid evaluation of quant research agents.**
- Why now: Vals is paid by the companies it scores, and Mercor sells data to the labs it scores. APEX focuses on banking, not quant research.
- Wedge: private, rotating quant-research tasks (factor replication, data-cleaning traps, leakage traps), with funds paying for build-versus-buy scorecards.
- First 10 customers: hedge-fund heads of AI comparing vendors such as Reflexivity, LinqAlpha and Boosted.ai, plus data vendors that want neutral proof.
- Kill criterion: buyers will not pay for a second evaluation cycle, or Vals launches a buyer-side quant suite first.

**5. Metering and entitlement gateway for small data vendors.**
- Why now: Bigdata.com's per-token licensing, Carbon Arc's consumption pricing and x402 payments show demand for per-query billing. Small alternative-data vendors have an MCP endpoint but no billing behind it.
- Wedge: hosted MCP plus usage metering, licence terms and agent-friendly pricing.
- First 10 customers: niche alternative-data and fundamentals vendors (the Apptopia, Quiver and Dakota tier) and university data labs.
- Kill criterion: Carbon Arc or FactSet's marketplace signs up most of your target vendors first.

**6. Crowding monitor for agent-made signals.**
- Why now: LLM forecasters show pairwise error correlation of 0.70 under preference-optimized fine-tuning ([monoculture paper](https://scispace.com/papers/preference-optimization-drives-monoculture-in-llm-prediction-jeya3exc2oqn)), and Numerai reports more than 100,000 agent MCP sessions.
- Wedge: a score of how far a submitted signal overlaps public factors and other agents' typical outputs.
- First 10 customers: tournament contributors, operators of crowd platforms, and small funds licensing signals.
- Kill criterion: in a backtest, measured crowding does not predict decay out of sample.

**7. Trace observability for trading agents.**
- Why now: the DX paper shows harness and trace work cut fabrication from 57% to 3%, and found volatility-blind sizing that operators had not noticed.
- Wedge: trace analytics that flag invented rules, sizing that ignores volatility, and stuck winning positions.
- First 10 customers: teams running agent fleets (Olas, Condor or Vibe-Trading live users), crypto prop shops, and academic arenas.
- Kill criterion: general LLM observability tools add finance-specific checks, or operators will not share traces.

**8. Paper replication as a service.**
- Why now: Griffin described replication as the step-change use case at Citadel (unverified single-speaker remark), and RD-Agent ships a fin_factor_report scenario.
- Wedge: turn a finance paper PDF into a reproducible Qlib or LEAN implementation plus a replication report.
- First 10 customers: finance PhD students, faculty running empirical courses, research desks at small funds, and journal replication editors.
- Kill criterion: a general coding agent with no special tooling replicates at least 70% of a 20-paper test set unaided.

## 7. Ten companies most worth studying or applying to

1. **[Man Group](https://www.man.com/news-centre/man-group-anthropic-partnership).** The most concrete public account of agents producing live signals ("several dozen"), with a human committee gate. It is the model to copy for governance.
2. **[Numerai](https://github.com/numerai/example-scripts).** The only agent-facing incentive design tied to a real fund: staking makes contributors pay for bad signals, and it exposes an MCP server and agent skills you can use today.
3. **[Microsoft RD-Agent and Qlib](https://github.com/microsoft/RD-Agent).** The clearest open reference for a closed research loop, and a good base for a thesis project.
4. **[QuantConnect](https://www.quantconnect.com/docs/v2/ai-assistance/predefined-agents/mia).** A real execution environment and the one clean agent-pricing model found (paid agent nodes).
5. **[Databento](https://databento.com/blog/series-c).** Profitable and very small (39 people) with a $1.1B valuation. It shows that raw, licensed data is where agent demand turns into revenue.
6. **[Vals AI](https://www.vals.ai/benchmarks/finance_agent).** The default finance-agent yardstick. Studying it helps you see both what to measure and where its independence problem lies.
7. **[Daloopa](https://daloopa.com/blog/press-release/47-million-series-c).** A neutral supplier to every assistant and a case study in source-linked data as a moat. A quant fund is on its cap table.
8. **[Bridgewater AIA Labs](https://www.bridgewater.com/aia-labs).** The largest example of AI-originated logic running client money, and an honest one: it lagged the human flagship in 2025.
9. **[Alpaca](https://alpaca.markets/agentic).** The regulated execution layer most agent builders end up calling. It is a good place to learn suitability and supervision for agent order flow.
10. **[Rogo](https://news.bgov.com/private-equity/ex-junior-bankers-ai-startup-leaps-to-3-75-billion-valuation).** The fastest-growing vertical workflow company (more than $100M ARR, company-reported). It shows what distribution inside banks is worth while model vendors move into the same market.

Also worth reading: [Norm Ai](https://www.lawnext.com/2025/11/norm-ai-raises-50-million-from-blackstone-launches-ai-native-law-firm.html) and [ValidMind's Atryum](https://www.businesswire.com/news/home/20240327181854/en) on agents supervising agents, and the [DX production papers](https://scispace.com/papers/operating-layer-controls-for-onchain-language-model-agents-6q0jxew626pf) on what agents actually do with real money.

## 8. What would change this view

Any of these would weaken the thesis:
- an audited, multi-year live record from an agent-originated strategy;
- a buyer-paid evaluator gaining traction;
- regulators writing agent-specific supervision rules;
- an exclusive data deal between a model vendor and a major content owner, which would make the model layer itself defensible.
