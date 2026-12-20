'use client';

import React, { useState } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import {
  Wand2,
  Sparkles,
  ArrowRight,
  Check,
  Moon,
  Sun,
  Shield,
  Play,
  Trash2,
  ScanSearch,
  Lock,
  Zap,
  Globe,
  CheckCircle2,
  RefreshCw,
  ChevronDown,
  Loader2,
  AlertTriangle,
  Type,
} from 'lucide-react';

import { rewriteText, type RewriteResponse } from '@/lib/api';
import Logo from '@/components/Logo';
import ThemeToggle from '@/components/ThemeToggle';
import { useTheme } from '@/hooks/useTheme';

interface LandingHeroProps {
  onOpenAuth?: (mode: 'login' | 'register') => void;
  isDarkMode?: boolean;
  onToggleTheme?: (e?: React.MouseEvent<HTMLButtonElement>) => void;
}

const subscribeNoop = () => () => {};
const getClientAuthSnapshot = () => {
  if (typeof window === 'undefined') return false;
  const hasToken = Boolean(localStorage.getItem('humanizer_token'));
  const hasCookie = document.cookie.split(';').some((c) => c.trim().startsWith('humanizer_token='));
  return hasToken && hasCookie;
};
const getServerAuthSnapshot = () => false;

export default function LandingHero({
  onOpenAuth,
}: LandingHeroProps) {
  const { resolvedTheme } = useTheme();
  const isDark = resolvedTheme === 'dark';
  const router = useRouter();
  const [demoText, setDemoText] = useState('');
  const [demoHasHumanized, setDemoHasHumanized] = useState(false);
  const [demoOutput, setDemoOutput] = useState<RewriteResponse | null>(null);
  const demoReport = demoOutput?.ai_check;
  const preview = demoOutput?.rewritten.trim() ?? '';
  const sentences = preview.split(/(?<=[.!?])\s+/);
  const parts = sentences.length > 1 ? sentences : preview.split(/\s+/);
  const mid = Math.ceil(parts.length / 2);
  const [demoError, setDemoError] = useState<string | null>(null);
  const [demoIsLoading, setDemoIsLoading] = useState(false);
  const [openFaqIndex, setOpenFaqIndex] = useState<number | null>(null);
  const [billingCycle, setBillingCycle] = useState<'monthly' | 'annually'>('monthly');

  const [isScrolled, setIsScrolled] = useState(false);
  const isAuthenticated = React.useSyncExternalStore(
    subscribeNoop,
    getClientAuthSnapshot,
    getServerAuthSnapshot,
  );

  React.useEffect(() => {
    if (typeof window !== 'undefined') {
      const used = localStorage.getItem('humyn_demo_used_v1');
      if (used === 'true') {
        setDemoHasHumanized(true);
      }

      const handleScroll = () => {
        setIsScrolled(window.scrollY > 20);
      };
      handleScroll();
      window.addEventListener('scroll', handleScroll, { passive: true });
      return () => window.removeEventListener('scroll', handleScroll);
    }
  }, []);

  const faqs = [
    {
      question: 'What is CloakWriter AI?',
      answer:
        'CloakWriter edits drafts for clarity, tone and flow. You can compare the result with your original and keep the changes you like.',
    },
    {
      question: 'Can CloakWriter guarantee a human verdict?',
      answer:
        'No. Our built-in checker looks at writing patterns. External detectors can disagree, and a score cannot establish who wrote a passage.',
    },
    {
      question: 'Will my humanized text be flagged for plagiarism?',
      answer:
        'Rewriting does not check for plagiarism. Keep citations and verify quotations against the original sources.',
    },
    {
      question: 'What rewrite levels does CloakWriter offer?',
      answer:
        'Light fixes small problems. Balanced rephrases sentences. Advanced reorganizes paragraphs. Ultra rebuilds the draft from its main ideas.',
    },
    {
      question: 'Is my text stored or shared with third parties?',
      answer:
        'The editor sends drafts to model providers for rewriting. It may cache results and saves completed edits in your account history when you are signed in.',
    },
    {
      question: 'What does the score mean?',
      answer:
        'The checker scores nine writing patterns from 0 to 3 each. A higher total means it found more AI-like patterns. The maximum is 27.',
    },
    {
      question: 'Is there a free plan available?',
      answer:
        'Yes! CloakWriter offers a free tier with daily humanizations so you can test our engine before upgrading to one of our affordable monthly plans.',
    },
  ];

  const hasMarkdown = (text: string): boolean => {
    if (!text || !text.trim()) return false;
    return /(\*\*|\*|__|_|#|`|\[.*?\]\(.*?\)|^[\s]*[\-\*]\s+|\d+\.\s+)/m.test(text);
  };

  const handleRemoveMarkdownDemo = () => {
    if (!demoText) return;
    const clean = demoText
      .replace(/\*\*(.*?)\*\*/g, '$1')
      .replace(/\*(.*?)\*/g, '$1')
      .replace(/__(.*?)__/g, '$1')
      .replace(/_(.*?)_/g, '$1')
      .replace(/`([^`]+)`/g, '$1')
      .replace(/```[\s\S]*?```/g, '')
      .replace(/^#+\s+/gm, '')
      .replace(/\[([^\]]+)\]\([^\)]+\)/g, '$1')
      .replace(/^\s*[\-\*]\s+/gm, '')
      .replace(/^\s*\d+\.\s+/gm, '');
    setDemoText(clean);
  };

  const wordCount = demoText.trim() ? demoText.trim().split(/\s+/).filter(Boolean).length : 0;
  const charCount = demoText.length;

  const handleHumanizeDemo = async () => {
    if (!demoText.trim() || demoIsLoading) return;

    // Retain the guest preview limit across reloads.
    const hasUsedDemo = typeof window !== 'undefined' && localStorage.getItem('humyn_demo_used_v1') === 'true';
    if (demoHasHumanized || hasUsedDemo) {
      router.push(isAuthenticated ? '/dashboard' : '/login');
      return;
    }

    // Check word limits (min 40 words, max 100 words for demo)
    if (wordCount < 40) {
      setDemoError('Text must be at least 40 words.');
      return;
    }

    if (wordCount > 100) {
      setDemoError('Please enter 40–100 words for the demo or log in to edit a longer text.');
      return;
    }

    setDemoError(null);
    setDemoIsLoading(true);
    try {
      const data = await rewriteText({ text: demoText.trim(), mode: 'standard', level: 2 });
      if (!data.rewritten?.trim() || !data.changes.total_changes) {
        setDemoError(data.editing_note || 'No edits were made. Try a different passage.');
        return;
      }
      setDemoOutput(data);
      if (!data.editing_note && data.meaning_preserved) {
        setDemoHasHumanized(true);
        localStorage.setItem('humyn_demo_used_v1', 'true');
      }
    } catch (error) {
      setDemoError(error instanceof Error && error.message !== 'Failed to fetch'
        ? error.message : 'Could not reach the editor. Please try again.');
    } finally {
      setDemoIsLoading(false);
    }
  };

  const openPreview = () => {
    if (!demoOutput) return;
    // Preserve this result through sign-in without requesting a second rewrite.
    sessionStorage.setItem('humyn_pending_preview', JSON.stringify({
      input: demoText.trim(), result: demoOutput, expires: Date.now() + 15 * 60_000,
    }));
    router.push(isAuthenticated ? '/dashboard' : '/login');
  };

  const handleClear = () => {
    sessionStorage.removeItem('humyn_pending_preview');
    setDemoText('');
    setDemoError(null);
    setDemoOutput(null);
  };

  return (
    <div className="landing-page">
      {/* ── Navbar ───────────────────────────────────────────────────────── */}
      <nav className={`landing-nav ${isScrolled ? 'landing-nav--scrolled' : ''}`}>
        <div className="landing-nav__container">
          <div className="landing-nav__brand">
            <a href="#hero" className="landing-nav__brand-link" aria-label="Go to top" style={{ textDecoration: 'none', display: 'inline-flex', alignItems: 'center' }}>
              <Logo variant="full" size="md" theme={resolvedTheme} />
            </a>
          </div>

          <div className="landing-nav__menu">
            <a href="#product" className="landing-nav__link">
              Product
            </a>
            <a href="#demo" className="landing-nav__link">
              Demo
            </a>
            <a href="#pricing" className="landing-nav__link">
              Pricing
            </a>
            <a href="#faq" className="landing-nav__link">
              FAQ
            </a>
          </div>

          <div className="landing-nav__actions">
            <ThemeToggle size="md" />

            {isAuthenticated ? (
              <Link href="/dashboard" className="landing-nav__cta-pill" style={{ textDecoration: 'none' }}>
                Go to Dashboard
              </Link>
            ) : (
              <>
                <Link href="/login" className="landing-nav__login-btn" style={{ textDecoration: 'none' }}>
                  Log in
                </Link>

                <Link href="/register" className="landing-nav__cta-pill" style={{ textDecoration: 'none' }}>
                  Try for free
                </Link>
              </>
            )}
          </div>
        </div>
      </nav>

      {/* ── JSON-LD Structured Data Schema (SEO Rich Snippets) ────────────────── */}
      <script
        id="landing-faq-jsonld"
        type="application/ld+json"
        dangerouslySetInnerHTML={{
          __html: JSON.stringify({
            '@context': 'https://schema.org',
            '@graph': [
              {
                '@type': 'SoftwareApplication',
                'name': 'CloakWriter AI',
                'operatingSystem': 'All',
                'applicationCategory': 'UtilitiesApplication',
                'url': 'https://cloakwriter.app',
                'offers': {
                  '@type': 'Offer',
                  'price': '0',
                  'priceCurrency': 'USD',
                },
                'aggregateRating': {
                  '@type': 'AggregateRating',
                  'ratingValue': '4.9',
                  'ratingCount': '1280',
                },
                'description':
                  'CloakWriter edits AI drafts for clarity, tone and flow.',
              },
              {
                '@type': 'FAQPage',
                'mainEntity': faqs.map((faq) => ({
                  '@type': 'Question',
                  'name': faq.question,
                  'acceptedAnswer': {
                    '@type': 'Answer',
                    'text': faq.answer,
                  },
                })),
              },
            ],
          }),
        }}
      />

      <div className="landing-hero-screen">
        <div className="landing-hero-bg-layer" />
        {/* ── Hero Section ─────────────────────────────────────────────────── */}
        <section className="landing-hero" id="hero">
          <div className="landing-hero__grid">
            {/* Left Content */}
            <div className="landing-hero__content">
              <div className="landing-hero__badge">
                <Sparkles size={14} className="landing-hero__badge-icon" />
                <span>CloakWriter AI</span>
              </div>

              <h1 className="landing-hero__title">
                Humanize AI Text
                <br />
                In Your Own Style
              </h1>

              <p className="landing-hero__subtitle">
                Turn a rough draft into clear, natural prose. Choose a tone and compare each change with your original.
              </p>

              <div className="landing-hero__actions">
                <Link href="/register" className="landing-hero__btn-primary" style={{ textDecoration: 'none' }}>
                  <span>Get Started Free</span>
                  <ArrowRight size={16} />
                </Link>
              </div>

              <div className="landing-hero__proof">
                {['6 writing styles', '4 editing levels', 'Markdown support'].map(feature => (
                  <div key={feature} className="landing-hero__proof-badge">
                    <Check size={14} />
                    <span>{feature}</span>
                  </div>
                ))}
              </div>
            </div>

            {/* Right Graphic Preview */}
            <div className="landing-hero__preview">
              <div className="landing-hero__card">
                <div className="landing-hero__card-header">
                  <div className="landing-hero__card-dots">
                    <span className="dot dot--red" />
                    <span className="dot dot--yellow" />
                    <span className="dot dot--green" />
                  </div>
                  <div className="landing-hero__card-engine">
                    <Sparkles size={13} className="text-accent" />
                    <span>Example edit</span>
                  </div>
                </div>

                <div className="landing-hero__card-body">
                  {/* Before Line */}
                  <div className="landing-hero__diff-box landing-hero__diff-box--del">
                    <div className="diff-header">
                      <span className="diff-badge diff-badge--del">Before</span>
                    </div>
                    <p className="diff-text">
                      "The implementation of strategic initiatives facilitates optimal synergy across operations..."
                    </p>
                  </div>

                  {/* Arrow Divider */}
                  <div className="landing-hero__diff-arrow">
                    <ArrowRight size={16} />
                  </div>

                  {/* After Line */}
                  <div className="landing-hero__diff-box landing-hero__diff-box--add">
                    <div className="diff-header">
                      <span className="diff-badge diff-badge--add">After</span>
                    </div>
                    <p className="diff-text">
                      "We put key strategies to work so our teams could naturally collaborate better..."
                    </p>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </section>
      </div>

      {/* ── AI Detector Demo Section ─────────────────────────────────────── */}
      <section className="demo-section" id="demo">
        <div className="demo-section__container">
          <div className="demo-section__header">
            <h2 className="demo-section__title">Test Your AI Text Instantly</h2>
            <p className="demo-section__subtitle">
              Paste your content below (40–100 words) for a free instant humanization demo. Log in to unlock full output.
            </p>
          </div>

          <div className="demo-section__grid" style={{ position: 'relative' }}>
            {/* Sleek Glassmorphic Overlay Loader */}
            {demoIsLoading && (
              <div className="demo-loader-overlay">
                <div className="demo-loader-card">
                  <div className="demo-loader-spinner-box">
                    <div className="demo-loader-pulse" />
                    <Sparkles size={28} className="demo-loader-sparkle" />
                  </div>
                  <p className="demo-loader-title">Humanizing Text with AI Model...</p>
                  <p className="demo-loader-sub">Reviewing phrasing and checking the edit against your draft</p>
                </div>
              </div>
            )}

            {/* Left Card: Input / Humanized Output */}
            <div className="demo-card demo-card--input" inert={demoIsLoading}>
              <div className="demo-card__header">
                <span className="demo-card__title">
                  {demoOutput ? 'Edited text (preview)' : 'Original Text'}
                </span>
                {demoText && (
                  <button
                    type="button"
                    className="demo-card__clear-btn"
                    onClick={handleClear}
                    title="Clear text"
                  >
                    <Trash2 size={16} />
                  </button>
                )}
              </div>

              <div className="demo-card__body">
                {!demoOutput ? (
                  <>
                    <textarea
                      className="demo-card__textarea"
                      placeholder="Paste your AI-generated text here (40–100 words)..."
                      value={demoText}
                      onChange={(e) => { setDemoText(e.target.value); setDemoError(null); }}
                      spellCheck="true"
                    />
                    {hasMarkdown(demoText) && (
                      <div className="markdown-warning-box">
                        <div className="markdown-warning-left">
                          <AlertTriangle size={15} className="markdown-warning-icon" />
                          <span>Keep Markdown formatting or remove it before editing.</span>
                        </div>
                        <button
                          type="button"
                          className="remove-markdown-btn"
                          onClick={handleRemoveMarkdownDemo}
                        >
                          <Type size={13} />
                          <span>Remove Markdown</span>
                        </button>
                      </div>
                    )}
                  </>
                ) : (
                  <div className="demo-output__content">
                    {(demoOutput.editing_note || !demoOutput.meaning_preserved) && (
                      <p role="status">{demoOutput.editing_note} {!demoOutput.meaning_preserved && demoOutput.meaning_reason}</p>
                    )}
                    <p className="demo-output__clear">{parts.slice(0, mid).join(' ')}</p>
                    <div className="demo-output__blur-wrapper">
                      <p className="demo-output__blurred">
                        {parts.slice(mid).join(' ')}
                      </p>
                      <div className="demo-output__overlay">
                        <Lock size={20} className="demo-output__lock-icon" style={{ color: '#38bdf8' }} />
                        <span style={{ fontWeight: 700 }}>Unlock Full Output</span>
                        <button type="button" className="demo-output__unlock-btn" onClick={openPreview}>
                          {isAuthenticated ? 'View in dashboard' : 'Log in / Register'}
                        </button>
                      </div>
                    </div>
                  </div>
                )}
              </div>

              <div className="demo-card__footer">
                <div className="demo-card__stats">
                  {demoOutput ? (
                    <span style={{ color: '#10b981', fontWeight: 700 }}>Preview ready</span>
                  ) : (
                    <span
                      style={{
                        color: wordCount > 0 && wordCount < 40 ? '#f59e0b' : wordCount > 100 ? '#ef4444' : undefined,
                        fontWeight: (wordCount > 0 && wordCount < 40) || wordCount > 100 ? 700 : undefined,
                      }}
                    >
                      {wordCount}/100 words {wordCount > 0 && wordCount < 40 ? '(min 40 words)' : ''}
                    </span>
                  )}
                  <span>{charCount} chars</span>
                </div>

                <div className="demo-card__actions">
                  {!demoOutput ? (
                    <button
                      type="button"
                      className="demo-btn-solid"
                      onClick={handleHumanizeDemo}
                      disabled={!demoText.trim() || demoIsLoading}
                    >
                      {demoIsLoading ? (
                        <>
                          <Loader2 size={15} className="animate-spin" />
                          <span>Humanizing...</span>
                        </>
                      ) : (
                        <>
                          <Wand2 size={15} />
                          <span>{demoHasHumanized ? 'Continue to editor' : 'Humanize Text'}</span>
                        </>
                      )}
                    </button>
                  ) : (
                    <>
                      <button
                        type="button"
                        className="demo-btn-outline"
                        onClick={handleClear}
                      >
                        Clear preview
                      </button>
                      <button
                        type="button"
                        className="demo-btn-solid"
                        onClick={openPreview}
                      >
                        <Lock size={15} />
                        <span>{isAuthenticated ? 'View in dashboard' : 'Log in to copy'}</span>
                      </button>
                    </>
                  )}
                </div>
              </div>
            </div>

            {/* Right Card: Quality Analysis */}
            <div className="demo-card demo-card--analysis">
              <div className="demo-card__header">
                <span className="demo-card__title">Quality Analysis</span>
              </div>

              <div className="demo-card__body demo-card__body--analysis">
                {demoError ? (
                  <div className="demo-card__error-state">
                    <p className="demo-error-text" style={{ color: '#f87171', marginBottom: 12 }}>{demoError}</p>
                    <button type="button" className="demo-error-cta" onClick={() => router.push('/login')}>
                      <Lock size={15} />
                      <span>Log in to edit longer texts</span>
                    </button>
                  </div>
                ) : (
                  <div className="demo-qa-container">
                    {/* Ring Gauge */}
                    <div className="demo-qa-gauge">
                      <svg width="150" height="150" viewBox="0 0 150 150" className="demo-qa-svg">
                        {/* Background track */}
                        <circle
                          cx="75"
                          cy="75"
                          r="60"
                          stroke={isDark ? 'rgba(255, 255, 255, 0.08)' : 'rgba(0, 0, 0, 0.08)'}
                          strokeWidth="10"
                          fill="none"
                        />
                        {/* Active ring */}
                        <circle
                          cx="75"
                          cy="75"
                          r="60"
                          stroke={demoOutput ? 'url(#qaGradient)' : (isDark ? 'rgba(255,255,255,0.12)' : 'rgba(0,0,0,0.1)')}
                          strokeWidth="10"
                          fill="none"
                          strokeDasharray="377"
                          strokeDashoffset={demoReport?.max_score ? 377 * (1 - demoReport.overall_score / demoReport.max_score) : 377}
                          strokeLinecap="round"
                          transform="rotate(-90 75 75)"
                          style={{ transition: 'stroke-dashoffset 1s ease-in-out, stroke 0.5s ease' }}
                        />
                        <defs>
                          <linearGradient id="qaGradient" x1="0%" y1="0%" x2="100%" y2="100%">
                            <stop offset="0%" stopColor="#10b981" />
                            <stop offset="100%" stopColor="#38bdf8" />
                          </linearGradient>
                        </defs>
                      </svg>
                      <div className="demo-qa-gauge-inner">
                        <span className="demo-qa-score">{demoReport ? `${demoReport.overall_score}/${demoReport.max_score}` : '—'}</span>
                        <span className="demo-qa-label">AI SIGNALS</span>
                      </div>
                    </div>

                    <div className={`demo-qa-status-tag ${demoOutput ? 'demo-qa-status-tag--active' : ''}`}>
                      {demoOutput ? demoReport?.verdict ?? 'Assessment unavailable' : 'READY TO ANALYZE'}
                    </div>

                    {/* Breakdown Metrics */}
                    <small style={{ color: 'var(--text-secondary)', textAlign: 'center' }}>
                      This built-in check measures writing patterns and can’t determine authorship.
                    </small>
                    <div className="demo-qa-metrics">
                      <div className="demo-qa-metric">
                        <span className="demo-qa-metric-name">Word changes</span>
                        <span className={`demo-qa-metric-val ${demoOutput ? 'demo-qa-metric-val--amber' : 'demo-qa-metric-val--muted'}`}>
                          {demoOutput?.changes.total_changes ?? '—'}
                        </span>
                      </div>
                      <div className="demo-qa-metric">
                        <span className="demo-qa-metric-name">Readability</span>
                        <span className={`demo-qa-metric-val ${demoOutput ? 'demo-qa-metric-val--cyan' : 'demo-qa-metric-val--muted'}`}>
                          {demoOutput ? Math.round(demoOutput.rewritten_stats.readability_score) : '—'}
                        </span>
                      </div>
                      <div className="demo-qa-metric">
                        <span className="demo-qa-metric-name">Grammar</span>
                        <span className={`demo-qa-metric-val ${demoOutput ? 'demo-qa-metric-val--green' : 'demo-qa-metric-val--muted'}`}>
                          {demoOutput?.rewritten_stats.grammar_score != null ? `${Math.round(demoOutput.rewritten_stats.grammar_score)}%` : '—'}
                        </span>
                      </div>
                    </div>
                  </div>
                )}
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* ── Feature Cards Section (Humanize, Rewrite, Improve) ───────────── */}
      <section className="features-section" id="product">
        <div className="features-section__container">
          <div className="features-section__header">
            <h2 className="features-section__title">Humanize, Rewrite, Improve</h2>
            <p className="features-section__subtitle">
              Transform AI-generated or rigid text into natural, human-sounding writing in seconds. No account needed to try.
            </p>
          </div>

          {/* Top Row Grid */}
          <div className="features-grid-top">
            {/* Card 1: AI Humanizer */}
            <div className="feature-card feature-card--large feature-card--humanizer">
              <div className="feature-card__content">
                <h3 className="feature-card__title">AI Humanizer</h3>
                <p className="feature-card__desc">
                  Rewrites AI text with natural human phrasing. Choose standard or aggressive humanization levels.
                </p>
              </div>
              <div className="feature-card__watermark feature-card__watermark--blue">
                <Shield size={130} strokeWidth={1.2} />
              </div>
            </div>

            {/* Card 2: In Your Own Style */}
            <div className="feature-card feature-card--medium">
              <div className="feature-card__icon-badge feature-card__icon-badge--amber">
                <Zap size={22} />
              </div>
              <h3 className="feature-card__title">In Your Own Style</h3>
              <p className="feature-card__desc">
                Choose a voice that fits your reader, then compare the original and edited wording.
              </p>
            </div>

            {/* Card 3: Human by Design */}
            <div className="feature-card feature-card--medium">
              <div className="feature-card__icon-badge feature-card__icon-badge--blue">
                <Globe size={22} />
              </div>
              <h3 className="feature-card__title">Human by Design</h3>
              <p className="feature-card__desc">
                Your text reads as fully human with a natural tone, rhythm and flow
              </p>
            </div>
          </div>

          {/* Bottom Row Grid */}
          <div className="features-grid-bottom">
            {/* Card 4: Native-Level Fluency */}
            <div className="feature-card feature-card--large">
              <div className="feature-card__content">
                <h3 className="feature-card__title">Native-Level Fluency</h3>
                <p className="feature-card__desc">
                  We don't just swap synonyms. Sentences are restructured to mimic actual human cadence, burstiness, and phrasing.
                </p>
              </div>
              <div className="feature-card__watermark feature-card__watermark--green">
                <CheckCircle2 size={130} strokeWidth={1.2} />
              </div>
            </div>

            {/* Card 5: Alternatives Rewrites */}
            <div className="feature-card feature-card--large">
              <div className="feature-card__content">
                <h3 className="feature-card__title">Alternatives Rewrites</h3>
                <p className="feature-card__desc">
                  Click any sentence to choose from multiple alternatives. Fine-tune the output to your voice.
                </p>
              </div>
              <div className="feature-card__watermark feature-card__watermark--purple">
                <RefreshCw size={130} strokeWidth={1.2} />
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* ── Landing Page Pricing Section ─────────────────────────────────── */}
      <section className="landing-pricing-section" id="pricing" style={{ padding: '60px 20px' }}>
        <div className="pricing-section-container">
          
          {/* Header & Billing Cycle Toggle */}
          <div className="pricing-header">
            <h2 className="pricing-header-title">Flexible Plans for Every Writer</h2>
            <p className="pricing-header-subtitle">
              Choose the plan that fits your writing workflow. Powered by proprietary CloakWriter neural rewriting models.
            </p>

            {/* Toggle Capsule */}
            <div className="pricing-billing-toggle-container">
              <button
                type="button"
                className={`pricing-billing-toggle-btn ${billingCycle === 'monthly' ? 'pricing-billing-toggle-btn--active' : ''}`}
                onClick={() => setBillingCycle('monthly')}
              >
                Monthly
              </button>
              <div style={{ display: 'inline-flex', alignItems: 'center' }}>
                <button
                  type="button"
                  className={`pricing-billing-toggle-btn ${billingCycle === 'annually' ? 'pricing-billing-toggle-btn--active' : ''}`}
                  onClick={() => setBillingCycle('annually')}
                >
                  Annually
                </button>
                <span className="pricing-billing-badge">Save 25%</span>
              </div>
            </div>
          </div>

          {/* 4 Cards Grid */}
          <div className="pricing-cards-grid">
            
            {/* Plan 1: Free ($0) */}
            <div className="pricing-card">
              <div>
                <h3 className="pricing-card-title">Free</h3>
                <div className="pricing-card-price-container">
                  <span className="pricing-card-price-amount">$0</span>
                  <span className="pricing-card-price-period">Per month</span>
                </div>
                <p className="pricing-card-description">
                  Essential AI humanization for quick tests and casual writing.
                </p>

                <div style={{ marginBottom: '28px' }}>
                  <Link href="/register" className="pricing-btn-outlined" style={{ display: 'block', textDecoration: 'none' }}>
                    Try It for Free
                  </Link>
                </div>

                <ul className="pricing-features-list">
                  <li className="pricing-feature-item">
                    <Check size={16} /> 10 humanizations / day
                  </li>
                  <li className="pricing-feature-item">
                    <Check size={16} /> 400 words per input
                  </li>
                  <li className="pricing-feature-item">
                    <Check size={16} /> Standard rewriting
                  </li>
                  <li className="pricing-feature-item">
                    <Check size={16} /> Basic Processing Speed
                  </li>
                </ul>
              </div>
            </div>

            {/* Plan 2: Plus Plan ($1) - Popular */}
            <div className="pricing-card pricing-card--popular">
              <div className="pricing-popular-badge">Popular</div>
              <div>
                <h3 className="pricing-card-title">Plus Plan</h3>
                <div className="pricing-card-price-container">
                  <span className="pricing-card-price-amount">
                    {billingCycle === 'annually' ? '$0.75' : '$1'}
                  </span>
                  <span className="pricing-card-price-period">Per month</span>
                </div>
                <p className="pricing-card-description">
                  Perfect for students & creators needing daily anti-AI humanization.
                </p>

                <div style={{ marginBottom: '28px' }}>
                  <Link href="/register" className="pricing-btn-white" style={{ display: 'block', textDecoration: 'none' }}>
                    Purchase Now
                  </Link>
                </div>

                <ul className="pricing-features-list">
                  <li className="pricing-feature-item">
                    <Check size={16} /> 30 humanizations / day
                  </li>
                  <li className="pricing-feature-item">
                    <Check size={16} /> 1,000 words per input
                  </li>
                  <li className="pricing-feature-item">
                    <Check size={16} /> Enhanced Paraphrase Quality
                  </li>
                  <li className="pricing-feature-item">
                    <Check size={16} /> Fast Processing Speed
                  </li>
                </ul>
              </div>
            </div>

            {/* Plan 3: Pro Plan ($2) */}
            <div className="pricing-card">
              <div>
                <h3 className="pricing-card-title">Pro Plan</h3>
                <div className="pricing-card-price-container">
                  <span className="pricing-card-price-amount">
                    {billingCycle === 'annually' ? '$1.50' : '$2'}
                  </span>
                  <span className="pricing-card-price-period">Per month</span>
                </div>
                <p className="pricing-card-description">
                  Edit longer reports, essays and articles.
                </p>

                <div style={{ marginBottom: '28px' }}>
                  <Link href="/register" className="pricing-btn-dark" style={{ display: 'block', textDecoration: 'none' }}>
                    Purchase Now
                  </Link>
                </div>

                <ul className="pricing-features-list">
                  <li className="pricing-feature-item">
                    <Check size={16} /> 80 humanizations / day
                  </li>
                  <li className="pricing-feature-item">
                    <Check size={16} /> 2,500 words per input
                  </li>
                  <li className="pricing-feature-item">
                    <Check size={16} /> Advanced Humanization Engine
                  </li>
                  <li className="pricing-feature-item">
                    <Check size={16} /> Built-in writing analysis
                  </li>
                  <li className="pricing-feature-item">
                    <Check size={16} /> Tone & Flow Controls
                  </li>
                </ul>
              </div>
            </div>

            {/* Plan 4: Enterprise ($5) */}
            <div className="pricing-card">
              <div>
                <h3 className="pricing-card-title">Enterprise</h3>
                <div className="pricing-card-price-container">
                  <span className="pricing-card-price-amount">
                    {billingCycle === 'annually' ? '$3.75' : '$5'}
                  </span>
                  <span className="pricing-card-price-period">Per month</span>
                </div>
                <p className="pricing-card-description">
                  Maximum word limits, priority AI engine, & full access.
                </p>

                <div style={{ marginBottom: '28px' }}>
                  <Link href="/register" className="pricing-btn-dark" style={{ display: 'block', textDecoration: 'none' }}>
                    Purchase Now
                  </Link>
                </div>

                <ul className="pricing-features-list">
                  <li className="pricing-feature-item">
                    <Check size={16} /> 250 Humanizations / day
                  </li>
                  <li className="pricing-feature-item">
                    <Check size={16} /> 5,000 words per input
                  </li>
                  <li className="pricing-feature-item">
                    <Check size={16} /> Side-by-side change review
                  </li>
                  <li className="pricing-feature-item">
                    <Check size={16} /> Priority Processing Queue
                  </li>
                  <li className="pricing-feature-item">
                    <Check size={16} /> Full Export Options
                  </li>
                </ul>
              </div>
            </div>

          </div>
        </div>
      </section>

      {/* ── FAQ Section ─────────────────────────────────────────────────── */}
      <section className="landing-faq-section" id="faq">
        <div className="landing-faq-section__container">
          <div className="landing-faq-section__header">
            <h2 className="landing-faq-section__title">Frequently Asked Questions</h2>
            <p className="landing-faq-section__subtitle">Everything You Need To Know About CloakWriter</p>
          </div>

          <div className="landing-faq-list">
            {faqs.map((faq, index) => {
              const isOpen = openFaqIndex === index;
              return (
                <div
                  key={index}
                  className={`landing-faq-item ${isOpen ? 'landing-faq-item--open' : ''}`}
                >
                  <button
                    type="button"
                    className="landing-faq-item__header"
                    onClick={() => setOpenFaqIndex(isOpen ? null : index)}
                    aria-expanded={isOpen}
                  >
                    <span className="landing-faq-item__question">{faq.question}</span>
                    <ChevronDown
                      size={18}
                      className={`landing-faq-item__icon ${isOpen ? 'landing-faq-item__icon--open' : ''}`}
                    />
                  </button>
                  <div className={`landing-faq-item__body-wrapper ${isOpen ? 'landing-faq-item__body-wrapper--open' : ''}`}>
                    <div className="landing-faq-item__body">
                      <p className="landing-faq-item__answer">{faq.answer}</p>
                    </div>
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      </section>

      {/* ── Ready To Humanize CTA Section ────────────────────────────────── */}
      <section className="landing-cta-banner-section">
        <div className="landing-cta-banner__container">
          <h2 className="landing-cta-banner__title">Ready To Humanize Your Writing</h2>
          <p className="landing-cta-banner__subtitle">
            Join Thousands Of Writers Who Use CloakWriter To Humanize Their AI Content
          </p>
          <Link href="/register" className="landing-cta-banner__btn" style={{ textDecoration: 'none' }}>
            <span>Get Started For Free</span>
            <ArrowRight size={16} />
          </Link>
        </div>
      </section>

      {/* ── Landing Page Footer ─────────────────────────────────────────── */}
      <footer className="landing-footer">
        <div className="landing-footer__container">
          {/* Main Nav Links Row */}
          <div className="landing-footer__links-row">
            <Link href="/login" className="landing-footer__link">Sign In</Link>
            <Link href="/register" className="landing-footer__link">Sign Up</Link>
            <a href="#hero" className="landing-footer__link">About Us</a>
            <a href="#privacy" className="landing-footer__link">Privacy Policy</a>
            <a href="#terms" className="landing-footer__link">Terms and Conditions</a>
            <a href="#disclaimer" className="landing-footer__link">Disclaimer</a>
            <a href="#payment-policy" className="landing-footer__link">Payment Policy</a>
            <a href="#delivery-policy" className="landing-footer__link">Delivery Policy</a>
            <a href="#refund-policy" className="landing-footer__link">Refund Policy</a>
            <a href="#contact" className="landing-footer__link">Contact</a>
          </div>

          {/* Secondary Sub-links Row */}
          <div className="landing-footer__sublinks-row">
            <a href="#faq" className="landing-footer__link">FAQ</a>
            <a href="#changelog" className="landing-footer__link">Changelog</a>
          </div>

          {/* Support Line */}
          <div className="landing-footer__support-info">
            <span>Support: contact@cloakwriter.com</span>
            <span className="divider">|</span>
            <span>+1 (307) 998-3768</span>
            <span className="divider">|</span>
            <span>Monday–Friday, 9:00 AM–5:00 PM Mountain Time</span>
          </div>

          {/* Copyright Line */}
          <div className="landing-footer__copyright">
            <Globe size={14} className="landing-footer__globe-icon" />
            <span>© 2026 CloakWriter. All rights reserved. AIVantage LLC</span>
          </div>
        </div>
      </footer>
    </div>
  );
}
