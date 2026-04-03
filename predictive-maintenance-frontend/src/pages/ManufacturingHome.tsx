import { Activity, BarChart3, BrainCircuit, ChevronRight, Factory, FlaskConical, Radar } from 'lucide-react';
import { Link } from 'react-router-dom';
import { Card, CardContent, CardHeader, CardTitle } from '../components/ui/card';
import { Button } from '../components/ui/button';

const modules = [
  {
    title: 'Preventive Maintenance',
    description: 'Upload telemetry, monitor asset risk, review failure modes, and inspect recommended actions.',
    path: '/maintenance',
    icon: Activity,
    badge: 'Live Operations',
  },
  {
    title: 'Baseline vs Experiment',
    description: 'Compare operating windows, quantify drift, and review engineering evidence across runs.',
    path: '/compare',
    icon: BarChart3,
    badge: 'Comparison',
  },
  {
    title: 'AI Data Analysis',
    description: 'Profile datasets, generate analysis plans, run statistical workflows, and review result narratives.',
    path: '/analyzer',
    icon: BrainCircuit,
    badge: 'Analyzer',
  },
  {
    title: 'Live Drift AI',
    description: 'Simulate live process signals, detect drift online, and rank likely upstream root causes before PLC integration.',
    path: '/live-monitoring',
    icon: Radar,
    badge: 'Streaming',
  },
  {
    title: 'DOE Validation',
    description: 'Validate baseline versus experiment changes with stability scoring, confidence, and report output.',
    path: '/doe',
    icon: FlaskConical,
    badge: 'Validation',
  },
];

export function ManufacturingHome() {
  return (
    <div className="min-h-screen bg-[radial-gradient(circle_at_top,_rgba(255,255,255,0.95),_rgba(227,235,240,0.92)_34%,_rgba(210,221,228,0.96)_100%)]">
      <div className="mx-auto flex max-w-7xl flex-col gap-10 px-4 py-8 md:px-6 md:py-10">
        <section className="overflow-hidden rounded-3xl border border-slate-200 bg-slate-950 text-slate-50 shadow-[0_30px_80px_rgba(15,23,42,0.28)]">
          <div className="grid gap-8 px-6 py-8 md:grid-cols-[1.3fr_0.9fr] md:px-10 md:py-10">
            <div className="space-y-5">
              <div className="inline-flex items-center gap-2 rounded-full border border-white/15 bg-white/10 px-3 py-1 text-xs uppercase tracking-[0.25em] text-slate-200">
                <Factory className="h-3.5 w-3.5" />
                Manufacturing Intelligence Hub
              </div>
              <div className="space-y-3">
                <h1 className="max-w-3xl text-4xl font-semibold tracking-tight md:text-5xl">
                  One manufacturing app for monitoring, analysis, DOE, and engineering decisions.
                </h1>
                <p className="max-w-2xl text-sm leading-6 text-slate-300 md:text-base">
                  This workspace now acts as the main manufacturing web app. Preventive maintenance,
                  AI-guided analysis, baseline comparisons, and DOE validation all live behind one
                  navigation shell and one backend.
                </p>
              </div>
              <div className="flex flex-wrap gap-3">
                <Button asChild className="bg-white text-slate-950 hover:bg-slate-100">
                  <Link to="/maintenance">Open Preventive Maintenance</Link>
                </Button>
                <Button asChild variant="outline" className="border-white/20 bg-transparent text-white hover:bg-white/10">
                  <Link to="/analyzer">Go To AI Data Analysis</Link>
                </Button>
              </div>
            </div>

            <div className="grid gap-4 sm:grid-cols-2 md:grid-cols-1">
              <div className="rounded-2xl border border-white/10 bg-white/5 p-5 backdrop-blur">
                <div className="text-xs uppercase tracking-[0.2em] text-slate-300">Unified Surface</div>
                <div className="mt-2 text-2xl font-semibold">4 Core Workflows</div>
                <div className="mt-2 text-sm text-slate-300">
                  A single route shell now fronts all critical manufacturing tools.
                </div>
              </div>
              <div className="rounded-2xl border border-cyan-400/25 bg-cyan-400/10 p-5">
                <div className="text-xs uppercase tracking-[0.2em] text-cyan-100">Current Capability</div>
                <div className="mt-2 text-2xl font-semibold text-white">Operations + Analysis</div>
                <div className="mt-2 text-sm text-cyan-50/90">
                  Maintenance telemetry, AI-assisted analysis, DOE validation, and comparison reporting.
                </div>
              </div>
            </div>
          </div>
        </section>

        <section className="grid gap-5 md:grid-cols-2 xl:grid-cols-4">
          {modules.map((module) => {
            const Icon = module.icon;
            return (
              <Card
                key={module.title}
                className="border-slate-200/90 bg-white/90 shadow-[0_18px_40px_rgba(15,23,42,0.08)] transition-transform duration-200 hover:-translate-y-1"
              >
                <CardHeader className="space-y-4">
                  <div className="flex items-center justify-between">
                    <div className="flex h-11 w-11 items-center justify-center rounded-2xl bg-slate-900 text-white">
                      <Icon className="h-5 w-5" />
                    </div>
                    <span className="rounded-full bg-slate-100 px-2.5 py-1 text-[11px] font-medium uppercase tracking-[0.18em] text-slate-600">
                      {module.badge}
                    </span>
                  </div>
                  <div>
                    <CardTitle className="text-xl text-slate-950">{module.title}</CardTitle>
                  </div>
                </CardHeader>
                <CardContent className="space-y-5">
                  <p className="text-sm leading-6 text-slate-600">{module.description}</p>
                  <Button asChild variant="outline" className="w-full justify-between border-slate-300 bg-transparent">
                    <Link to={module.path}>
                      Open Module
                      <ChevronRight className="h-4 w-4" />
                    </Link>
                  </Button>
                </CardContent>
              </Card>
            );
          })}
        </section>
      </div>
    </div>
  );
}
