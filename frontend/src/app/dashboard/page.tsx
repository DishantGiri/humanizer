'use client';

import React, { useState, useEffect, useRef, useCallback } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import {
  LayoutDashboard,
  Wand2,
  User,
  CreditCard,
  HelpCircle,
  ChevronLeft,
  Trash2,
  Copy,
  Download,
  Check,
  Sparkles,
  CircleDot,
  Loader2,
  X,
  AlertTriangle,
  LogOut,
  ArrowRight,
  MoreVertical,
  Type,
  ShieldAlert,
  Menu,
  Calendar,
  ShieldCheck,
  Gauge,
  Sun,
  Moon,
  UploadCloud,
  FileText,
  FileUp,
  Eye,
  Code2,
} from 'lucide-react';
import dynamic from 'next/dynamic';
import TextInput from '@/components/TextInput';
import { CheckResults, QualityPanel, PreferencesPanel, ToolPicker, tools, type Tool } from '@/components/WritingTools';
import WritingProfileEditor from '@/components/WritingProfileEditor';
import './writing-tools.css';
import ModeSelector from '@/components/ModeSelector';
import LevelSelector from '@/components/LevelSelector';
import { toast } from '@/components/Toast';
import Logo from '@/components/Logo';
import Navbar from '@/components/Navbar';
import ThemeToggle from '@/components/ThemeToggle';
import { useTheme } from '@/hooks/useTheme';
import DynamicSeo from '@/components/DynamicSeo';
import LottieLoader from '@/components/LottieLoader';
import MarkdownRenderer from '@/components/MarkdownRenderer';
import {
  countProseWords,
  detectMarkdown,
  stripMarkdown,
  getMarkdownDownloadFilename,
} from '@/lib/markdown';
import { getAvatarInitial } from '@/lib/utils';
import {
  rewriteTextStream, analyzeText, runAICheck, rewriteSentence, analyzePair,
  checkDetectors, retryHumanizeUntilPass, runDeepAnalysis,
  type Preferences, type TextStats, type AICheckReport, type DetectorCheckReport, type DeepAnalysisReport,
  parseUploadedFile,
  getCurrentUser,
  getUserFromToken,
  logoutUser,
  type RewriteMode,
  type RewriteLevel,
  type RewriteResponse,
  type User as UserType,
} from '@/lib/api';

// ── Local Render Error Boundary (keeps input editor alive on preview crashes) ──

class RenderErrorBoundary extends React.Component<
  { fallback: React.ReactNode; resetKey?: string; children: React.ReactNode },
  { hasError: boolean; lastKey?: string }
> {
  constructor(props: { fallback: React.ReactNode; resetKey?: string; children: React.ReactNode }) {
    super(props);
    this.state = { hasError: false, lastKey: props.resetKey };
  }

  static getDerivedStateFromError(): { hasError: boolean } {
    return { hasError: true };
  }

  static getDerivedStateFromProps(
    nextProps: { resetKey?: string },
    prevState: { hasError: boolean; lastKey?: string },
  ) {
    if (nextProps.resetKey !== prevState.lastKey) {
      return { hasError: false, lastKey: nextProps.resetKey };
    }
    return null;
  }

  componentDidCatch(err: Error) {
    console.error('Preview render error contained:', err);
  }

  render() {
    if (this.state.hasError) {
      return this.props.fallback;
    }
    return this.props.children;
  }
}

// ── Dynamically Loaded Views (Code Splitting for Fast Initial Load) ────────

const ViewSkeleton = () => (
  <div style={{ display: 'flex', flexDirection: 'column', gap: '20px', padding: '10px 0' }}>
    <div className="skeleton-shimmer" style={{ width: '240px', height: '32px', borderRadius: '8px' }} />
    <div className="skeleton-shimmer" style={{ width: '100%', height: '280px', borderRadius: '16px' }} />
    <div className="skeleton-shimmer" style={{ width: '100%', height: '200px', borderRadius: '16px' }} />
  </div>
);

const DashboardView = dynamic(() => import('@/components/DashboardView'), {
  loading: ViewSkeleton,
});
const PricingView = dynamic(() => import('@/components/PricingView'), {
  loading: ViewSkeleton,
});
const AccountView = dynamic(() => import('@/components/AccountView'), {
  loading: ViewSkeleton,
});
const AdminView = dynamic(() => import('@/components/AdminView'), {
  loading: ViewSkeleton,
});
const AuthModal = dynamic(() => import('@/components/AuthModal'));
const DiffView = dynamic(() => import('@/components/DiffView'));
import { HighlightedOutputText } from '@/components/DiffView';
import DetectorCheckPanel from '@/components/DetectorCheckPanel';
import DeepAnalysisDashboard from '@/components/DeepAnalysisDashboard';

function DashboardSkeleton({ sidebarCollapsed = false }: { sidebarCollapsed?: boolean }) {
  return (
    <div className={`dashboard-layout ${sidebarCollapsed ? 'dashboard-layout--collapsed' : ''}`} style={{ minHeight: '100vh', background: 'var(--bg-primary)' }}>
      <aside className="sidebar" style={{ pointerEvents: 'none' }}>
        <div className="sidebar__brand">
          <div className="skeleton-shimmer" style={{ width: 140, height: 36, borderRadius: 8 }} />
        </div>
        <nav className="sidebar__menu" style={{ display: 'flex', flexDirection: 'column', gap: 8, marginTop: 24 }}>
          {[1, 2, 3, 4].map((i) => (
            <div key={i} className="skeleton-shimmer" style={{ width: '100%', height: 40, borderRadius: 8 }} />
          ))}
        </nav>
      </aside>
      <main className="main-panel">
        <header className="navbar" style={{ borderBottom: '1px solid var(--border-subtle)' }}>
          <div className="skeleton-shimmer" style={{ width: 120, height: 24, borderRadius: 6 }} />
        </header>
        <div className="content-container" style={{ padding: '24px' }}>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
            <div className="skeleton-shimmer" style={{ width: '280px', height: 32, borderRadius: 8 }} />
            <div className="skeleton-shimmer" style={{ width: '100%', height: 320, borderRadius: 16 }} />
          </div>
        </div>
      </main>
    </div>
  );
}

export default function DashboardPage() {
  const router = useRouter();

  // ── State ──────────────────────────────────────────────────────────────

  const resultAnchor = useRef<HTMLDivElement>(null);
  const requestSeqRef = useRef(0);
  const abortControllerRef = useRef<AbortController | null>(null);
  const [tool, setTool] = useState<Tool>('humanizer');
  const [preferences, setPreferences] = useState<Preferences>({});
  const [profileReady, setProfileReady] = useState(false);
  const [checkStats, setCheckStats] = useState<TextStats | null>(null);
  const [checkReport, setCheckReport] = useState<AICheckReport | null>(null);
  const checking = tool === 'grammar' || tool === 'detector';
  const [inputText, updateInputText] = useState('');
  const [mode, setMode] = useState<RewriteMode>('natural');
  const [level, setLevel] = useState<RewriteLevel>(3);
  const [loading, setLoading] = useState(false);
  const [elapsedSeconds, setElapsedSeconds] = useState(0);
  const [progressStage, setProgressStage] = useState<{ stage: number; total: number; label: string } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [isLimitError, setIsLimitError] = useState(false);
  const [result, setResult] = useState<RewriteResponse | null>(null);
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [activeMenu, setActiveMenu] = useState('humanizer');
  const [copied, setCopied] = useState(false);
  const [highlightChanges, setHighlightChanges] = useState(true);
  const [syncingAnalysis, setSyncingAnalysis] = useState(false);
  const [checkingDetectors, setCheckingDetectors] = useState(false);
  const [retryingHumanize, setRetryingHumanize] = useState(false);
  const [detectorStatusMsg, setDetectorStatusMsg] = useState<string | null>(null);
  const [deepReport, setDeepReport] = useState<DeepAnalysisReport | null>(null);
  const [loadingDeepReport, setLoadingDeepReport] = useState(false);
  const outputText = result?.rewritten_text ?? result?.rewritten ?? '';

  // File upload & Markdown WYSIWYG state
  const [fileParsing, setFileParsing] = useState(false);
  const [isDraggingFile, setIsDraggingFile] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const [uploadedFileName, setUploadedFileName] = useState<string | null>(null);
  const [isMarkdownUpload, setIsMarkdownUpload] = useState(false);
  const [inputViewMode, setInputViewMode] = useState<'edit' | 'wysiwyg'>('edit');
  const [outputViewMode, setOutputViewMode] = useState<'wysiwyg' | 'raw'>('wysiwyg');

  // Auth state
  const [user, setUser] = useState<UserType | null>(null);
  const [token, setToken] = useState<string | null>(null);
  const [authChecking, setAuthChecking] = useState(true);
  const [authModalOpen, setAuthModalOpen] = useState(false);
  const [authModalMode, setAuthModalMode] = useState<'login' | 'register'>('login');

  // Sidebar User Account Popover Menu State
  const [userMenuOpen, setUserMenuOpen] = useState(false);
  const userMenuRef = useRef<HTMLDivElement>(null);

  // Mobile sidebar state
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const mobileSidebarRef = useRef<HTMLDivElement>(null);

  const closeMobileMenu = useCallback(() => setMobileMenuOpen(false), []);

  useEffect(() => {
    function handleClickOutside(e: MouseEvent) {
      if (userMenuRef.current && !userMenuRef.current.contains(e.target as Node)) {
        setUserMenuOpen(false);
      }
      if (mobileSidebarRef.current && !mobileSidebarRef.current.contains(e.target as Node)) {
        setMobileMenuOpen(false);
      }
    }
    document.addEventListener('mousedown', handleClickOutside);
  return () => document.removeEventListener('mousedown', handleClickOutside);
  }, []);

  // Prevent body scroll when mobile menu is open
  useEffect(() => {
    if (mobileMenuOpen) {
      document.body.style.overflow = 'hidden';
    } else {
      document.body.style.overflow = '';
    }
  return () => { document.body.style.overflow = ''; };
  }, [mobileMenuOpen]);



  // Theme state from global provider
  const { resolvedTheme } = useTheme();

  // Check saved session on mount
  useEffect(() => {
    const savedToken = localStorage.getItem('humanizer_token');
    const savedUser = localStorage.getItem('humanizer_user');

    if (!savedToken) {
      document.cookie = `humanizer_token=; path=/; expires=Thu, 01 Jan 1970 00:00:00 GMT; SameSite=Lax`;
      setAuthChecking(false);
      router.replace('/login');
      return;
    }

    setToken(savedToken);

    const preview = sessionStorage.getItem('humyn_pending_preview');
    if (preview) {
      sessionStorage.removeItem('humyn_pending_preview');
      try {
        const saved = JSON.parse(preview);
        if (saved.expires > Date.now() && typeof saved.input === 'string' &&
            typeof saved.result?.rewritten === 'string' && saved.result.changes && saved.result.rewritten_stats) {
          updateInputText(saved.input);
          setResult(saved.result);
        }
      } catch {
        // An unreadable preview should not prevent the editor from opening.
      }
    }

    // Fast instant hydration from JWT token payload / local storage
    const jwtUser = getUserFromToken(savedToken);
    if (savedUser) {
      try {
        setUser(JSON.parse(savedUser));
      } catch {
        if (jwtUser) setUser(jwtUser);
      }
    } else if (jwtUser) {
      setUser(jwtUser);
    }
    setAuthChecking(false);

    getCurrentUser(savedToken)
      .then((u) => {
        setUser(u);
        localStorage.setItem('humanizer_user', JSON.stringify(u));
        document.cookie = `humanizer_token=${savedToken}; path=/; max-age=2592000; SameSite=Lax`;
      })
      .catch(() => {
        if (!jwtUser) {
          localStorage.removeItem('humanizer_token');
          localStorage.removeItem('humanizer_user');
          document.cookie = `humanizer_token=; path=/; expires=Thu, 01 Jan 1970 00:00:00 GMT; SameSite=Lax`;
          setToken(null);
          setUser(null);
          router.replace('/login');
        }
      });

    // Pick up auth success/error messages from OAuth redirect
    const authSuccess = sessionStorage.getItem('humyn_auth_success');
    const authError = sessionStorage.getItem('humyn_auth_error');
    if (authSuccess) {
      toast.success(authSuccess);
      sessionStorage.removeItem('humyn_auth_success');
    }
    if (authError) {
      toast.danger(authError);
      sessionStorage.removeItem('humyn_auth_error');
    }
  }, [router]);

  // Fresh user profile fetcher
  const refreshUserData = useCallback(async (tokenOverride?: string | null) => {
    const activeToken = tokenOverride || token || localStorage.getItem('humanizer_token');
    if (!activeToken) return;
    try {
      const freshUser = await getCurrentUser(activeToken);
      setUser(freshUser);
      localStorage.setItem('humanizer_user', JSON.stringify(freshUser));
    } catch {
      // Background silent refresh failure can be safely ignored
    }
  }, [token]);

  // Sync fresh user whenever activeMenu tab changes
  useEffect(() => {
    if (token) {
      refreshUserData(token);
    }
  }, [activeMenu, token, refreshUserData]);

  // ── Handlers ───────────────────────────────────────────────────────────

  const handleAuthSuccess = (u: UserType, t: string) => {
    setUser(u);
    setToken(t);
    localStorage.setItem('humanizer_token', t);
    localStorage.setItem('humanizer_user', JSON.stringify(u));
    document.cookie = `humanizer_token=${t}; path=/; max-age=2592000; SameSite=Lax`;
  };

  const handleLogout = async () => {
    if (token) {
      await logoutUser(token);
    }
    setUser(null);
    setToken(null);
    localStorage.removeItem('humanizer_token');
    localStorage.removeItem('humanizer_user');
    document.cookie = `humanizer_token=; path=/; expires=Thu, 01 Jan 1970 00:00:00 GMT; SameSite=Lax`;
    router.push('/login');
  };

  const handleProcessFile = async (file: File) => {
    if (!file) return;

    const allowedExtensions = ['.docx', '.pdf', '.txt', '.md', '.markdown', '.rtf', '.csv'];
    const fileName = file.name.toLowerCase();
    const isAllowed = allowedExtensions.some((ext) => fileName.endsWith(ext));

    if (!isAllowed) {
      toast.danger('Please upload a valid document (.docx, .pdf, .txt, or .md).');
      return;
    }

    if (file.size > 15 * 1024 * 1024) {
      toast.danger('File size exceeds the 15MB limit.');
      return;
    }

    const isMdExt = fileName.endsWith('.md') || fileName.endsWith('.markdown');

    setFileParsing(true);
    try {
      if (fileName.endsWith('.txt') || isMdExt) {
        const text = await file.text();
        const clean = text.trim();
        if (!clean) {
          toast.danger('The selected text file is empty.');
          return;
        }
        setInputText(clean);
        setUploadedFileName(file.name);
        setIsMarkdownUpload(isMdExt);
        setInputViewMode(isMdExt || detectMarkdown(clean) ? 'wysiwyg' : 'edit');
        const words = countProseWords(clean, isMdExt || detectMarkdown(clean));
        toast.success(`Loaded "${file.name}" (${words.toLocaleString()} words)`);
      } else {
        const res = await parseUploadedFile(file, token);
        if (!res.text || !res.text.trim()) {
          toast.danger('No readable text could be extracted from this document.');
          return;
        }
        setInputText(res.text);
        setUploadedFileName(res.filename);
        setIsMarkdownUpload(false);
        setInputViewMode(detectMarkdown(res.text) ? 'wysiwyg' : 'edit');
        toast.success(`Loaded "${res.filename}" (${res.word_count.toLocaleString()} words)`);
      }
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Failed to parse uploaded document.';
      toast.danger(msg);
    } finally {
      setFileParsing(false);
      if (fileInputRef.current) {
        fileInputRef.current.value = '';
      }
    }
  };

  const handleFileInputChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (file) {
      handleProcessFile(file);
    }
  };

  const handleDragOver = (e: React.DragEvent) => {
    e.preventDefault();
    e.stopPropagation();
    if (!isDraggingFile) setIsDraggingFile(true);
  };

  const handleDragLeave = (e: React.DragEvent) => {
    e.preventDefault();
    e.stopPropagation();
    setIsDraggingFile(false);
  };

  const handleDrop = (e: React.DragEvent) => {
    e.preventDefault();
    e.stopPropagation();
    setIsDraggingFile(false);
    const file = e.dataTransfer.files?.[0];
    if (file) {
      handleProcessFile(file);
    }
  };

  const cancelInFlight = useCallback(() => {
    if (abortControllerRef.current) {
      abortControllerRef.current.abort();
      abortControllerRef.current = null;
    }
    requestSeqRef.current += 1;
  }, []);

  const resetResults = useCallback(() => {
    cancelInFlight();
    setCheckStats(null);
    setCheckReport(null);
    setError(null);
    setResult(null);
    setProgressStage(null);
  }, [cancelInFlight]);

  const setInputText = (text: string) => {
    updateInputText(text);
    setCheckStats(null);
    setCheckReport(null);
    setError(null);
    setIsLimitError(false);
  };

  useEffect(() => {
    if (!loading) {
      setElapsedSeconds(0);
      return;
    }
    const started = Date.now();
    const timer = window.setInterval(() => {
      setElapsedSeconds(Math.floor((Date.now() - started) / 1000));
    }, 1000);
    return () => window.clearInterval(timer);
  }, [loading]);

  useEffect(() => {
    if (!loading && (checkStats || result)) {
      resultAnchor.current?.scrollIntoView({ block: 'start', behavior: 'instant' });
    }
  }, [loading, checkStats, result]);

  const handleToolChange = (next: Tool) => {
    if (tool === next) return;
    setLoading(false);
    setTool(next);
    setProfileReady(false);
    resetResults();
  };

  const handleModeChange = (newMode: RewriteMode) => {
    setMode(newMode);
    setLoading(false);
    resetResults();
  };

  const handleLevelChange = (newLevel: RewriteLevel) => {
    setLevel(newLevel);
    setLoading(false);
    resetResults();
  };

  const handleCancelRewrite = () => {
    cancelInFlight();
    setLoading(false);
    setProgressStage(null);
    toast.info('Request cancelled.');
  };

  const handleRewrite = async () => {
    if (!inputText.trim()) {
      toast.danger('Please enter some text to rewrite.');
      return;
    }

    const preserveMarkdown = isMarkdownUpload || detectMarkdown(inputText);
    const currentWordCount = countProseWords(inputText, preserveMarkdown);
    if (!checking && currentWordCount < 40) {
      toast.danger('Text must be at least 40 words.');
      return;
    }

    if (!checking && preferences.word_count != null && (!Number.isInteger(preferences.word_count) ||
        preferences.word_count < 1 || preferences.word_count > 5000)) {
      toast.danger('Use a whole number between 1 and 5,000 for the target word count.');
      return;
    }

    resetResults();
    const requestId = requestSeqRef.current;
    const controller = new AbortController();
    abortControllerRef.current = controller;
    setLoading(true);
    setIsLimitError(false);
    setProgressStage({ stage: 1, total: 7, label: checking ? 'Checking your draft…' : 'Analyzing document…' });

    try {
      if (checking) {
        const [stats, report] = await Promise.all([
          analyzeText(inputText, controller.signal),
          tool === 'detector' ? runAICheck(inputText, token, controller.signal) : Promise.resolve(null),
        ]);
        if (requestId !== requestSeqRef.current) return;
        setCheckStats(stats);
        setCheckReport(report);
        return;
      }

      const activeMode: RewriteMode =
        tool === 'humanizer' ? mode : tool === 'personal' ? 'personal' : 'paraphrase';
      const outputFormat = preferences.output_format || 'original';
      const response = await rewriteTextStream(
        {
          ...preferences,
          text: inputText,
          level,
          preserve_markdown: outputFormat === 'short_essay' ? false : preserveMarkdown,
          mode: activeMode,
          use_profile: tool === 'personal',
          output_format: outputFormat,
          short_essay: outputFormat === 'short_essay',
          social_post: outputFormat === 'social_post',
        },
        token,
        {
          signal: controller.signal,
          onProgress: (stage, total, label) => {
            if (requestId === requestSeqRef.current) {
              setProgressStage({ stage, total, label });
            }
          },
        },
      );
      if (requestId !== requestSeqRef.current) return;
      setResult(response);
      if (response.is_markdown || preserveMarkdown) {
        setOutputViewMode('wysiwyg');
      }
      if (!response.meaning_preserved) {
        toast.warning(response.meaning_reason);
      } else if (response.editing_note) {
        toast.info(response.editing_note);
      } else {
        toast.success('Rewrite ready.');
      }

      if (token) {
        getCurrentUser(token).then((u) => {
          setUser(u);
          localStorage.setItem('humanizer_user', JSON.stringify(u));
        }).catch(() => {});
      }
    } catch (err) {
      if (requestId !== requestSeqRef.current) return;
      const message = err instanceof Error ? err.message : 'An unexpected error occurred.';
      if (message === 'Request cancelled.') return;
      setResult(null);
      const isPlanLimit =
        message.toLowerCase().includes('limit reached') ||
        message.toLowerCase().includes('allows up to') ||
        message.toLowerCase().includes('upgrade');
      if (isPlanLimit) {
        setIsLimitError(true);
        setError(message);
      } else {
        const displayMsg = /usage/i.test(message)
          ? message
          : `${message} No usage was charged.`;
        setError(displayMsg);
        toast.danger(displayMsg);
      }
    } finally {
      if (requestId === requestSeqRef.current) {
        setLoading(false);
        setProgressStage(null);
        abortControllerRef.current = null;
      }
    }
  };

  const applyCompletedTextUpdate = async (nextRewritten: string) => {
    if (!result) return;
    const activeMode: RewriteMode =
      tool === 'humanizer' ? mode : tool === 'personal' ? 'personal' : 'paraphrase';
    const baseOriginal = result.original_text ?? inputText;
    // Update authoritative text immediately
    setResult((prev) => (prev ? { ...prev, rewritten: nextRewritten, rewritten_text: nextRewritten } : prev));
    setSyncingAnalysis(true);
    try {
      const synced = await analyzePair({
        original_text: baseOriginal,
        rewritten_text: nextRewritten,
        mode: activeMode,
        level,
        preserve_markdown: Boolean(result.is_markdown),
      });
      setResult((prev) => {
        if (!prev) return prev;
        return {
          ...prev,
          rewritten: nextRewritten,
          rewritten_text: nextRewritten,
          analysis: synced.analysis,
          original_stats: synced.original_stats,
          rewritten_stats: synced.rewritten_stats,
          changes: synced.changes,
          reading_time: synced.reading_time,
          word_diff: synced.word_diff,
          similarity_metrics: synced.similarity_metrics,
          ai_check: synced.ai_check,
          sentence_changes: synced.sentence_changes,
          paragraph_changes: synced.paragraph_changes,
          meaning_preserved: synced.meaning_preserved,
        };
      });
    } catch {
      // Keep the updated text even if sync endpoint fails temporarily
    } finally {
      setSyncingAnalysis(false);
    }
  };

  const replaceAtOccurrence = (text: string, target: string, replacement: string, occurrenceHint: number): string => {
    const positions: number[] = [];
    let searchFrom = 0;
    while (searchFrom <= text.length) {
      const idx = text.indexOf(target, searchFrom);
      if (idx === -1) break;
      positions.push(idx);
      searchFrom = idx + Math.max(1, target.length);
    }
    if (!positions.length) return text;
    const chosenPos = positions.length === 1
      ? positions[0]
      : positions[Math.min(occurrenceHint, positions.length - 1)];
    return `${text.slice(0, chosenPos)}${replacement}${text.slice(chosenPos + target.length)}`;
  };

  const handleToggleSentence = (index: number, useOriginal: boolean) => {
    if (!result?.sentence_changes?.length) return;
    const target = result.sentence_changes.find((s) => s.index === index);
    if (!target || !target.original || !target.rewritten) return;
    const fromText = useOriginal ? target.rewritten : target.original;
    const toText = useOriginal ? target.original : target.rewritten;
    const current = result.rewritten_text ?? result.rewritten;
    if (!current.includes(fromText)) return;
    const priorMatches = result.sentence_changes
      .filter((s) => s.index < index && (useOriginal ? s.rewritten : s.original) === fromText)
      .length;
    applyCompletedTextUpdate(replaceAtOccurrence(current, fromText, toText, priorMatches));
  };

  const handleToggleParagraph = (index: number, useOriginal: boolean) => {
    if (!result?.paragraph_changes?.length) return;
    const target = result.paragraph_changes.find((p) => p.index === index);
    if (!target || !target.original || !target.rewritten) return;
    const fromText = useOriginal ? target.rewritten : target.original;
    const toText = useOriginal ? target.original : target.rewritten;
    const current = result.rewritten_text ?? result.rewritten;
    const parts = current.split(/\n{2,}/);
    if (index < parts.length && parts[index].trim() === fromText.trim()) {
      parts[index] = toText;
      applyCompletedTextUpdate(parts.join('\n\n'));
      return;
    }
    if (!current.includes(fromText)) return;
    const priorMatches = result.paragraph_changes
      .filter((p) => p.index < index && (useOriginal ? p.rewritten : p.original) === fromText)
      .length;
    applyCompletedTextUpdate(replaceAtOccurrence(current, fromText, toText, priorMatches));
  };

  const handleRequestAlternatives = async (sentence: string): Promise<string[]> => {
    const activeMode: RewriteMode =
      tool === 'humanizer' ? mode : tool === 'personal' ? 'personal' : 'paraphrase';
    const res = await rewriteSentence(
      {
        sentence,
        context: inputText.slice(0, 1200),
        mode: activeMode,
        level,
        count: 3,
        keywords: preferences.keywords,
      },
      token,
    );
    return res.alternatives;
  };

  const handleApplySentenceAlternative = (
    _index: number,
    originalSentence: string,
    currentRewritten: string,
    alternative: string,
  ) => {
    const current = result?.rewritten_text ?? result?.rewritten ?? '';
    const target = currentRewritten && current.includes(currentRewritten) ? currentRewritten : originalSentence;
    if (!target || !current.includes(target)) return;
    applyCompletedTextUpdate(current.replace(target, alternative));
    toast.success('Sentence updated.');
  };

  const handleClear = () => {
    resetResults();
    updateInputText('');
    setError(null);
    setIsLimitError(false);
    setUploadedFileName(null);
    setIsMarkdownUpload(false);
    setInputViewMode('edit');
    setOutputViewMode('wysiwyg');
  };

  const handleCopy = async (text: string) => {
    try {
      if (navigator.clipboard && window.isSecureContext) {
        await navigator.clipboard.writeText(text);
      } else {
        const textArea = document.createElement('textarea');
        textArea.value = text;
        textArea.style.position = 'fixed';
        textArea.style.left = '-999999px';
        textArea.style.top = '-999999px';
        document.body.appendChild(textArea);
        textArea.focus();
        textArea.select();
        document.execCommand('copy');
        document.body.removeChild(textArea);
      }
      setCopied(true);
      toast.success('Copied to clipboard.');
      setTimeout(() => setCopied(false), 2000);
    } catch (err) {
      console.error('Failed to copy text: ', err);
      toast.danger('Could not copy text.');
    }
  };

  const handleDownload = (text: string) => {
    const element = document.createElement('a');
    const file = new Blob([text], { type: 'text/plain;charset=utf-8' });
    const url = URL.createObjectURL(file);
    element.href = url;
    element.download = 'humanized_text.txt';
    document.body.appendChild(element);
    element.click();
    document.body.removeChild(element);
    URL.revokeObjectURL(url);
  };

  const handleDownloadMarkdown = (text: string) => {
    const element = document.createElement('a');
    const file = new Blob([text], { type: 'text/markdown;charset=utf-8' });
    const url = URL.createObjectURL(file);
    element.href = url;
    element.download = getMarkdownDownloadFilename(uploadedFileName);
    document.body.appendChild(element);
    element.click();
    document.body.removeChild(element);
    URL.revokeObjectURL(url);
  };

  const inputIsMarkdown = React.useMemo(
    () => isMarkdownUpload || detectMarkdown(inputText),
    [isMarkdownUpload, inputText],
  );
  const outputIsMarkdown = React.useMemo(
    () => Boolean(result?.is_markdown) || isMarkdownUpload || detectMarkdown(outputText),
    [result?.is_markdown, isMarkdownUpload, outputText],
  );

  const handleInputPaste: React.ClipboardEventHandler<HTMLTextAreaElement> = (e) => {
    const pasted = e.clipboardData?.getData('text/plain') || '';
    if (!pasted || !detectMarkdown(pasted)) return;
    e.preventDefault();
    const target = e.currentTarget;
    const start = target.selectionStart ?? inputText.length;
    const end = target.selectionEnd ?? inputText.length;
    const combined = `${inputText.slice(0, start)}${pasted}${inputText.slice(end)}`.slice(0, 40000);
    setInputText(combined);
    if (combined.length <= 8000) {
      setInputViewMode('wysiwyg');
    }
  };

  const handleRemoveMarkdown = () => {
    if (!inputText) return;
    setInputText(stripMarkdown(inputText));
    setIsMarkdownUpload(false);
    setInputViewMode('edit');
  };

  const handleRunLiveDetectorCheck = useCallback(async () => {
    if (!outputText.trim()) return;
    setCheckingDetectors(true);
    setDetectorStatusMsg(null);
    try {
      const report = await checkDetectors(outputText, true);
      setResult((prev) => (prev ? { ...prev, detector_checks: report } : prev));
      const extCount = report.external_executed_count;
      setDetectorStatusMsg(
        extCount > 0
          ? `Checked ${report.executed_count} detector(s) including ${extCount} live API(s).`
          : 'Checked CloakWriter Signals. External APIs had no active credits/keys.',
      );
    } catch (err) {
      setDetectorStatusMsg(err instanceof Error ? err.message : 'Detector check failed.');
    } finally {
      setCheckingDetectors(false);
    }
  }, [outputText]);

  const handleRetryHumanize = useCallback(async () => {
    if (!result || !outputText.trim()) return;
    setRetryingHumanize(true);
    setDetectorStatusMsg(null);
    try {
      const token = typeof window !== 'undefined' ? localStorage.getItem('humanizer_token') : null;
      const retryRes = await retryHumanizeUntilPass(
        {
          original_text: result.original_text ?? inputText,
          current_text: outputText,
          mode,
          level,
          max_attempts: 2,
          include_external: true,
          preserve_markdown: result.is_markdown ?? false,
          keywords: preferences.keywords ?? [],
        },
        token,
      );
      setResult((prev) =>
        prev
          ? {
              ...prev,
              rewritten: retryRes.rewritten_text,
              rewritten_text: retryRes.rewritten_text,
              detector_checks: retryRes.detector_checks,
              ...(retryRes.analysis ? { analysis: retryRes.analysis } : {}),
              ...(retryRes.original_stats ? { original_stats: retryRes.original_stats } : {}),
              ...(retryRes.rewritten_stats ? { rewritten_stats: retryRes.rewritten_stats } : {}),
              ...(retryRes.changes ? { changes: retryRes.changes } : {}),
              ...(retryRes.reading_time ? { reading_time: retryRes.reading_time } : {}),
              ...(retryRes.word_diff ? { word_diff: retryRes.word_diff } : {}),
              ...(retryRes.similarity_metrics ? { similarity_metrics: retryRes.similarity_metrics } : {}),
              ...(retryRes.ai_check ? { ai_check: retryRes.ai_check } : {}),
              ...(retryRes.sentence_changes ? { sentence_changes: retryRes.sentence_changes } : {}),
              ...(retryRes.paragraph_changes ? { paragraph_changes: retryRes.paragraph_changes } : {}),
              ...(typeof retryRes.meaning_preserved === 'boolean' ? { meaning_preserved: retryRes.meaning_preserved } : {}),
            }
          : prev,
      );
      setDetectorStatusMsg(
        retryRes.passed
          ? `Passed executed checks after ${retryRes.attempts} retry pass(es).`
          : retryRes.improved
            ? `Improved score after ${retryRes.attempts} retry pass(es) (factual checks kept intact).`
            : `Tried ${retryRes.attempts} retry pass(es); kept the safest lowest-signal draft.`,
      );
    } catch (err) {
      setDetectorStatusMsg(err instanceof Error ? err.message : 'Retry humanization failed.');
    } finally {
      setRetryingHumanize(false);
    }
  }, [result, outputText, inputText, mode, level, preferences.keywords]);

  const handleRunDeepAnalysis = useCallback(async () => {
    if (!outputText.trim()) return;
    setLoadingDeepReport(true);
    try {
      const rep = await runDeepAnalysis(outputText, result?.original_text ?? inputText, result?.is_markdown ?? false);
      setDeepReport(rep);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Deep analysis failed.');
    } finally {
      setLoadingDeepReport(false);
    }
  }, [outputText, result?.original_text, result?.is_markdown, inputText]);

  const activeDetectorReport: DetectorCheckReport | null = result?.detector_checks ?? (result?.ai_check
    ? {
        checked_at: new Date().toISOString(),
        overall_ai_percent: Math.round((100 * (result.ai_check.overall_score ?? 0)) / Math.max(1, result.ai_check.max_score ?? 27) * 10) / 10,
        overall_human_percent: Math.max(0, Math.round((100 - (100 * (result.ai_check.overall_score ?? 0)) / Math.max(1, result.ai_check.max_score ?? 27)) * 10) / 10),
        overall_status: result.ai_check.verdict === 'Human' ? 'pass' : result.ai_check.verdict?.includes('Mixed') ? 'mixed' : 'fail',
        all_passed: result.ai_check.verdict === 'Human',
        summary_label:
          result.ai_check.verdict === 'Human'
            ? 'The content appears to be human-written (internal check).'
            : 'Mixed or AI-like signals detected. Review wording or retry humanizing.',
        executed_count: 1,
        external_executed_count: 0,
        detectors: [
          {
            id: 'cloakwriter_signals',
            name: 'CloakWriter Signals',
            source: 'internal',
            status: result.ai_check.verdict === 'Human' ? 'pass' : result.ai_check.verdict?.includes('Mixed') ? 'mixed' : 'fail',
            ai_percent: Math.round((100 * (result.ai_check.overall_score ?? 0)) / Math.max(1, result.ai_check.max_score ?? 27) * 10) / 10,
            human_percent: null,
            reason: `Signals A–I score: ${result.ai_check.overall_score}/${result.ai_check.max_score}`,
          },
        ],
      }
    : null);

  // Render seamless skeleton matching layout while verifying auth on refresh
  if (authChecking) {
    return <DashboardSkeleton sidebarCollapsed={sidebarCollapsed} />;
  }

  if (!user) {
    return <DashboardSkeleton sidebarCollapsed={sidebarCollapsed} />;
  }

  const handleMobileNavClick = (menu: string) => {
    setActiveMenu(menu);
    setMobileMenuOpen(false);
  };

  return (
    <div suppressHydrationWarning className={`dashboard-layout ${sidebarCollapsed ? 'dashboard-layout--collapsed' : ''}`}>
      <DynamicSeo pageSlug="dashboard" />
      {/* ── Auth Modal ───────────────────────────────────────────────────── */}
      <AuthModal
        isOpen={authModalOpen}
        initialMode={authModalMode}
        onClose={() => setAuthModalOpen(false)}
        onSuccess={handleAuthSuccess}
      />

      {/* ── Mobile Overlay ────────────────────────────────────────────────── */}
      {mobileMenuOpen && (
        <div className="mobile-sidebar-overlay" onClick={closeMobileMenu} />
      )}

      {/* ── Mobile Sidebar ────────────────────────────────────────────────── */}
      <div ref={mobileSidebarRef} className={`mobile-sidebar ${mobileMenuOpen ? 'mobile-sidebar--open' : ''}`}>
        <div className="mobile-sidebar__header">
          <div onClick={() => { setActiveMenu('humanizer'); closeMobileMenu(); }} style={{ cursor: 'pointer' }}>
            <Logo variant="full" size="md" theme={resolvedTheme} />
          </div>
          <button type="button" className="mobile-sidebar__close" onClick={closeMobileMenu} aria-label="Close navigation menu">
            <X size={20} />
          </button>
        </div>
        <nav className="sidebar__menu">
          <button type="button" className={`sidebar__menu-item ${activeMenu === 'dashboard' ? 'sidebar__menu-item--active' : ''}`} onClick={() => handleMobileNavClick('dashboard')} aria-label="Dashboard view">
            <LayoutDashboard size={18} /><span className="sidebar__menu-text">Dashboard</span>
          </button>
          <button type="button" className={`sidebar__menu-item ${activeMenu === 'humanizer' ? 'sidebar__menu-item--active' : ''}`} onClick={() => handleMobileNavClick('humanizer')} aria-label="Humanizer editor">
            <Wand2 size={18} /><span className="sidebar__menu-text">Humanizer</span>
          </button>
          <button type="button" className={`sidebar__menu-item ${activeMenu === 'account' ? 'sidebar__menu-item--active' : ''}`} onClick={() => handleMobileNavClick('account')} aria-label="Account settings">
            <User size={18} /><span className="sidebar__menu-text">Account</span>
          </button>
          <button type="button" className={`sidebar__menu-item ${activeMenu === 'plans' ? 'sidebar__menu-item--active' : ''}`} onClick={() => handleMobileNavClick('plans')} aria-label="Plans and pricing">
            <CreditCard size={18} /><span className="sidebar__menu-text">Plans &amp; Pricing</span>
          </button>
          {user?.role === 'admin' && (
            <button type="button" className="sidebar__menu-item" onClick={() => { router.push('/admin/dashboard'); closeMobileMenu(); }} style={{ color: '#38bdf8' }} aria-label="Admin Portal">
              <ShieldAlert size={18} /><span className="sidebar__menu-text">Admin Portal</span>
            </button>
          )}
        </nav>
        <div className="sidebar__footer">
          <button type="button" className="sidebar__menu-item" onClick={handleLogout} aria-label="Log Out">
            <LogOut size={18} /><span className="sidebar__menu-text">Log Out</span>
          </button>
          {user && (
            <div className="mobile-sidebar__user">
              <div className="sidebar__user-avatar" style={{ width: 34, height: 34, fontSize: '0.95rem' }}>
                {user.avatar_url ? (
                  /* eslint-disable-next-line @next/next/no-img-element */
                  <img src={user.avatar_url} alt={user.name} referrerPolicy="no-referrer" onError={(e) => { (e.target as HTMLElement).style.display = 'none'; }} style={{ width: '100%', height: '100%', borderRadius: '50%', objectFit: 'cover' }} />
                ) : getAvatarInitial(user.name) ? (
                  getAvatarInitial(user.name)
                ) : (
                  <User size={16} />
                )}
              </div>
              <div style={{ display: 'flex', flexDirection: 'column', flex: 1, minWidth: 0, gap: '2px' }}>
                <span className="mobile-sidebar__user-name" style={{ fontSize: '0.88rem', fontWeight: 700, color: 'var(--text-primary)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                  {user.name}
                </span>
                <span className="mobile-sidebar__user-plan" style={{ fontSize: '0.72rem', fontWeight: 600, color: 'var(--accent-blue)', letterSpacing: '0.04em' }}>
                  {user.plan === 'enterprise' ? 'ENTERPRISE PLAN' : user.plan === 'pro' ? 'PRO PLAN' : (user.plan === 'plus' || user.plan === 'starter') ? 'PLUS PLAN' : 'FREE TIER'}
                </span>
              </div>
            </div>
          )}
        </div>
      </div>

      {/* ── Left Sidebar ─────────────────────────────────────────────────── */}
      <aside className="sidebar">
        <div className="sidebar__brand" style={{ cursor: 'pointer' }} onClick={() => setActiveMenu('humanizer')}>
          <Logo variant={sidebarCollapsed ? 'icon' : 'full'} size="md" theme={resolvedTheme} />
        </div>

        <nav className="sidebar__menu">
          <button
            type="button"
            className={`sidebar__menu-item ${activeMenu === 'dashboard' ? 'sidebar__menu-item--active' : ''}`}
            onClick={() => setActiveMenu('dashboard')}
            aria-label="Dashboard view"
          >
            <LayoutDashboard size={18} />
            <span className="sidebar__menu-text">Dashboard</span>
          </button>
          <button
            type="button"
            className={`sidebar__menu-item ${activeMenu === 'humanizer' ? 'sidebar__menu-item--active' : ''}`}
            onClick={() => setActiveMenu('humanizer')}
            aria-label="Humanizer editor"
          >
            <Wand2 size={18} />
            <span className="sidebar__menu-text">Humanizer</span>
          </button>
          <button
            type="button"
            className={`sidebar__menu-item ${activeMenu === 'account' ? 'sidebar__menu-item--active' : ''}`}
            onClick={() => setActiveMenu('account')}
            aria-label="Account settings"
          >
            <User size={18} />
            <span className="sidebar__menu-text">Account</span>
          </button>
          <button
            type="button"
            className={`sidebar__menu-item ${activeMenu === 'plans' ? 'sidebar__menu-item--active' : ''}`}
            onClick={() => setActiveMenu('plans')}
            aria-label="Plans and pricing"
          >
            <CreditCard size={18} />
            <span className="sidebar__menu-text">Plans &amp; Pricing</span>
          </button>

          {user?.role === 'admin' && (
            <button
              type="button"
              className="sidebar__menu-item"
              onClick={() => router.push('/admin/dashboard')}
              style={{ color: '#38bdf8' }}
              aria-label="Admin Portal"
            >
              <ShieldAlert size={18} />
              <span className="sidebar__menu-text">Admin Portal</span>
            </button>
          )}
        </nav>

        <div className="sidebar__footer">
          <button type="button" className="sidebar__menu-item" aria-label="Frequently Asked Questions">
            <HelpCircle size={18} />
            <span className="sidebar__menu-text">FAQ</span>
          </button>
          <button
            type="button"
            className="sidebar__menu-item"
            onClick={() => setSidebarCollapsed(!sidebarCollapsed)}
            aria-label={sidebarCollapsed ? "Expand sidebar menu" : "Collapse sidebar menu"}
          >
            <ChevronLeft className="sidebar__collapse-chevron" size={18} />
            <span className="sidebar__menu-text">Collapse Menu</span>
          </button>

          {/* User Account Profile Card & Sign Out Popover */}
          <div className="sidebar__user-container" ref={userMenuRef}>
            {userMenuOpen && user && (
              <div className="sidebar__user-popover">
                <div className="sidebar__user-popover-header">
                  <div className="sidebar__user-popover-avatar">
                    {user.avatar_url ? (
                      /* eslint-disable-next-line @next/next/no-img-element */
                      <img src={user.avatar_url} alt={user.name} referrerPolicy="no-referrer" onError={(e) => { (e.target as HTMLElement).style.display = 'none'; }} />
                    ) : getAvatarInitial(user.name) ? (
                      getAvatarInitial(user.name)
                    ) : (
                      <User size={18} />
                    )}
                  </div>
                  <div className="sidebar__user-popover-info">
                    <span className="sidebar__user-popover-name">{user.name}</span>
                    <span className="sidebar__user-popover-email">{user.email}</span>
                  </div>
                </div>

                <div className="sidebar__user-popover-divider" />

                <button
                  type="button"
                  className="sidebar__user-popover-item"
                  onClick={() => {
                    setActiveMenu('account');
                    setUserMenuOpen(false);
                  }}
                >
                  <User size={16} />
                  <span>Account Settings</span>
                </button>

                <button
                  type="button"
                  className="sidebar__user-popover-item"
                  onClick={() => {
                    setActiveMenu('plans');
                    setUserMenuOpen(false);
                  }}
                >
                  <CreditCard size={16} />
                  <span>Plans & Pricing</span>
                </button>

                <div className="sidebar__user-popover-divider" />

                <button
                  type="button"
                  className="sidebar__user-popover-item sidebar__user-popover-item--danger"
                  onClick={() => {
                    setUserMenuOpen(false);
                    handleLogout();
                  }}
                >
                  <LogOut size={16} />
                  <span>Log Out</span>
                </button>
              </div>
            )}

            {user ? (
              <button
                type="button"
                className={`sidebar__user-card ${userMenuOpen ? 'sidebar__user-card--active' : ''}`}
                onClick={() => setUserMenuOpen(!userMenuOpen)}
              >
                <div className="sidebar__user-avatar">
                  {user.avatar_url ? (
                    /* eslint-disable-next-line @next/next/no-img-element */
                    <img src={user.avatar_url} alt={user.name} referrerPolicy="no-referrer" onError={(e) => { (e.target as HTMLElement).style.display = 'none'; }} />
                  ) : getAvatarInitial(user.name) ? (
                    getAvatarInitial(user.name)
                  ) : (
                    <User size={16} />
                  )}
                </div>
                <div className="sidebar__user-details">
                  <span className="sidebar__user-name">{user.name}</span>
                  <span className="sidebar__user-plan">
                    {user.plan === 'enterprise' ? 'ENTERPRISE PLAN' : user.plan === 'pro' ? 'PRO PLAN' : (user.plan === 'plus' || user.plan === 'starter') ? 'PLUS PLAN' : 'FREE TIER'}
                  </span>
                </div>
                <MoreVertical size={16} className="sidebar__user-more-icon" />
              </button>
            ) : (
              <button
                type="button"
                className="sidebar__user-card"
                onClick={() => router.push('/login')}
              >
                <div className="sidebar__user-avatar">
                  <User size={16} />
                </div>
                <div className="sidebar__user-details">
                  <span className="sidebar__user-name">Log In / Register</span>
                  <span className="sidebar__user-plan">Access all features</span>
                </div>
                <ArrowRight size={14} className="sidebar__user-more-icon" />
              </button>
            )}
          </div>
        </div>
      </aside>

      {/* ── Main Panel ──────────────────────────────────────────────────── */}
      <main className="main-panel">
        {/* Mobile top bar */}
        <div className="mobile-topbar">
          <button type="button" className="mobile-topbar__hamburger" onClick={() => setMobileMenuOpen(true)} aria-label="Open menu">
            <Menu size={22} />
          </button>
          <div onClick={() => setActiveMenu('humanizer')} style={{ cursor: 'pointer' }}>
            <Logo variant="full" size="sm" theme={resolvedTheme} />
          </div>
          <ThemeToggle size="sm" />
        </div>
        <Navbar activeMenu={activeMenu} />

        <div className="content-container">
          {activeMenu === 'dashboard' ? (
            <DashboardView
              user={user}
              token={token}
              onUpdateUser={(updated) => {
                setUser(updated);
                localStorage.setItem('humanizer_user', JSON.stringify(updated));
              }}
              onNavigateToHumanizer={() => setActiveMenu('humanizer')}
              onNavigateToPricing={() => setActiveMenu('plans')}
              onRequireAuth={() => router.push('/login')}
            />
          ) : activeMenu === 'plans' ? (
            <PricingView
              user={user}
              token={token}
              onUpdateUser={(updated) => {
                setUser(updated);
                localStorage.setItem('humanizer_user', JSON.stringify(updated));
              }}
              onRequireAuth={() => router.push('/login')}
            />
          ) : activeMenu === 'account' ? (
            <AccountView
              user={user}
              token={token}
              onUpdateUser={(updated) => {
                setUser(updated);
                localStorage.setItem('humanizer_user', JSON.stringify(updated));
              }}
              onRequireAuth={() => router.push('/login')}
              onNavigateToPlans={() => setActiveMenu('plans')}
              onLogout={handleLogout}
            />
          ) : activeMenu === 'admin' ? (
            <AdminView user={user} token={token} />
          ) : (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 'var(--space-md)' }}>
              <div inert={loading}>
                <ToolPicker active={tool} onChange={handleToolChange} />
              </div>
              <div className="content-header">
                <h2 className="content-title">{tools[tool].title}</h2>
                <p className="content-subtitle">{tools[tool].description}</p>
              </div>

              <div className="writing-options" hidden={checking} inert={loading}>
                {tool === 'personal' && token && (
                  <WritingProfileEditor token={token} onReady={setProfileReady} />
                )}
                <div className="controls-bar-row">
                  {tool === 'humanizer' && <ModeSelector value={mode} onChange={handleModeChange} />}
                  <LevelSelector value={level} onChange={handleLevelChange} />
                </div>
                <PreferencesPanel value={preferences} onChange={p => { setPreferences(p); resetResults(); }} />
              </div>

              <div className="content-grid writing-grid">
                {/* Left Column: Input and output panels */}
                <div className="content-column-left">

                {/* Input Area */}
                <div
                  className={`card text-panel-box ${isDraggingFile ? 'text-panel-box--dragover' : ''}`}
                  inert={loading}
                  onDragOver={handleDragOver}
                  onDragLeave={handleDragLeave}
                  onDrop={handleDrop}
                >
                  {isDraggingFile && (
                    <div className="dropzone-overlay">
                      <div className="dropzone-overlay__icon">
                        <UploadCloud size={28} />
                      </div>
                      <div className="dropzone-overlay__title">Drop document here</div>
                      <div className="dropzone-overlay__subtitle">Supports .docx, .pdf, .txt, .md (up to 5,000 words on Enterprise)</div>
                    </div>
                  )}

                  <div className="card-header-bar">
                    <span className="card-header-bar__title" style={{ flexWrap: 'wrap' }}>
                      <CircleDot size={10} color="var(--accent-blue)" />
                      Original Text
                      {uploadedFileName && (
                        <span className="md-file-pill" title={uploadedFileName}>
                          <FileText size={11} />
                          {uploadedFileName}
                        </span>
                      )}
                    </span>
                    <div className="card-header-actions" style={{ display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap' }}>
                      {inputIsMarkdown && (
                        <div className="md-view-toggle" role="group" aria-label="Input view mode">
                          <button
                            type="button"
                            className={`md-view-toggle__btn ${inputViewMode === 'wysiwyg' ? 'md-view-toggle__btn--active' : ''}`}
                            onClick={() => setInputViewMode('wysiwyg')}
                            title="Show rendered WYSIWYG preview"
                          >
                            <Eye size={12} />
                            <span>WYSIWYG</span>
                          </button>
                          <button
                            type="button"
                            className={`md-view-toggle__btn ${inputViewMode === 'edit' ? 'md-view-toggle__btn--active' : ''}`}
                            onClick={() => setInputViewMode('edit')}
                            title="Edit raw Markdown source"
                          >
                            <Code2 size={12} />
                            <span>Markdown</span>
                          </button>
                        </div>
                      )}
                      <button
                        type="button"
                        className="card-header-upload-btn"
                        onClick={() => fileInputRef.current?.click()}
                        disabled={fileParsing}
                        title="Upload document (.docx, .pdf, .txt, .md)"
                        aria-label="Upload document file"
                      >
                        {fileParsing ? (
                          <Loader2 size={13} className="spinner-animate" />
                        ) : (
                          <UploadCloud size={14} />
                        )}
                        <span>{fileParsing ? 'Reading...' : 'Upload File'}</span>
                      </button>
                      <input
                        type="file"
                        ref={fileInputRef}
                        onChange={handleFileInputChange}
                        accept=".docx,.pdf,.txt,.md,.markdown,.rtf,.csv"
                        style={{ display: 'none' }}
                      />
                      {inputText && (
                        <button
                          type="button"
                          className="card-header-action-btn"
                          onClick={handleClear}
                          title="Clear text"
                          aria-label="Clear input text"
                        >
                          <Trash2 size={16} />
                        </button>
                      )}
                    </div>
                  </div>

                  {inputIsMarkdown && inputViewMode === 'wysiwyg' ? (
                    <RenderErrorBoundary
                      resetKey={inputText.slice(0, 80) + ':' + inputText.length}
                      fallback={
                        <TextInput
                          value={inputText}
                          onChange={setInputText}
                          onPaste={handleInputPaste}
                          placeholder={checking ? "Paste the text you want to check…" : "Paste your draft here or upload a document…"}
                        />
                      }
                    >
                      <div
                        className="md-input-preview"
                        onDoubleClick={() => setInputViewMode('edit')}
                        title="Double-click to edit raw Markdown"
                      >
                        <MarkdownRenderer content={inputText} />
                      </div>
                    </RenderErrorBoundary>
                  ) : (
                    <TextInput
                      value={inputText}
                      onChange={setInputText}
                      onPaste={handleInputPaste}
                      placeholder={checking ? "Paste the text you want to check…" : "Paste your draft here or upload a document…"}
                    />
                  )}

                  {inputIsMarkdown && (
                    <div className="md-preserved-bar">
                      <div className="md-preserved-bar__left">
                        <ShieldCheck size={15} className="md-preserved-bar__icon" />
                        <span>Markdown preserved — H1–H3 headings &amp; tables stay untouched</span>
                      </div>
                      <button
                        type="button"
                        className="remove-markdown-btn"
                        onClick={handleRemoveMarkdown}
                        aria-label="Strip markdown formatting"
                      >
                        <Type size={13} />
                        <span>Strip Markdown</span>
                      </button>
                    </div>
                  )}

                  <div className="card-footer-bar">
                    <div className="counter-chips">
                      {(() => {
                        const inputWords = countProseWords(inputText, inputIsMarkdown);
                        const planMaxMap: Record<string, number> = {
                          free: 400,
                          starter: 1000,
                          plus: 1000,
                          pro: 2500,
                          enterprise: 5000,
                        };
                        const maxWords = planMaxMap[user?.plan || 'free'] ?? 400;
                        const isUnderMin = !checking && inputWords > 0 && inputWords < 40;
                        const isOverMax = !checking && inputWords > maxWords;
                        return (
                          <>
                            <span
                              className={`chip ${isUnderMin || isOverMax ? 'chip--warning' : ''}`}
                              style={
                                isOverMax
                                  ? { color: '#f43f5e', borderColor: 'rgba(244, 63, 94, 0.45)' }
                                  : isUnderMin
                                    ? { color: '#f59e0b', borderColor: 'rgba(245, 158, 11, 0.4)' }
                                    : undefined
                              }
                            >
                              {inputWords} / {maxWords} words
                            </span>
                            {isUnderMin && (
                              <span className="chip" style={{ color: '#f59e0b', borderColor: 'rgba(245, 158, 11, 0.35)' }}>
                                Add at least 40 words — you have {inputWords}
                              </span>
                            )}
                            {isOverMax && (
                              <span className="chip" style={{ color: '#f43f5e', borderColor: 'rgba(244, 63, 94, 0.4)' }}>
                                Exceeds {maxWords}-word limit
                              </span>
                            )}
                          </>
                        );
                      })()}
                      <span className="chip">{inputText.length} chars</span>
                    </div>

                    <div className="action-buttons-group">
                      <button
                        id="rewrite-button"
                        type="button"
                        className="action-btn-solid"
                        disabled={(() => {
                          if (loading || fileParsing || !inputText.trim() || (tool === 'personal' && !profileReady)) {
                            return true;
                          }
                          if (checking) return false;
                          const inputWords = countProseWords(inputText, inputIsMarkdown);
                          const planMaxMap: Record<string, number> = {
                            free: 400,
                            starter: 1000,
                            plus: 1000,
                            pro: 2500,
                            enterprise: 5000,
                          };
                          const maxWords = planMaxMap[user?.plan || 'free'] ?? 400;
                          return inputWords < 40 || inputWords > maxWords;
                        })()}
                        onClick={handleRewrite}
                        aria-label={tools[tool].action}
                      >
                        {loading ? (
                          <Loader2 size={15} className="spinner-animate" />
                        ) : (
                          <Sparkles size={14} />
                        )}
                        {loading ? 'Working…' : tools[tool].action}
                      </button>
                    </div>
                  </div>
                </div>

                {(checkStats || result) && <div ref={resultAnchor} style={{ scrollMarginTop: '90px' }} />}
                {/* Output / Loading Area */}
                {loading && (
                  <div className="card text-panel-box text-panel-box--loading" style={{ padding: 0, overflow: 'hidden' }}>
                    <LottieLoader
                      message={progressStage?.label || (checking ? 'Checking your draft…' : 'Editing your draft…')}
                      size={110}
                      fullScreen={false}
                    />
                    {progressStage && !checking && (
                      <div className="progress-stage-bar">
                        <div className="progress-stage-bar__top">
                          <span>
                            Stage {progressStage.stage} of {progressStage.total}: {progressStage.label} ({elapsedSeconds}s)
                          </span>
                          <button type="button" className="diff-copy-btn" onClick={handleCancelRewrite}>
                            <X size={12} />
                            <span>Cancel</span>
                          </button>
                        </div>
                        <div className="progress-stage-bar__track">
                          <div
                            className="progress-stage-bar__fill"
                            style={{ width: `${Math.min(100, Math.round((progressStage.stage / progressStage.total) * 100))}%` }}
                          />
                        </div>
                      </div>
                    )}
                  </div>
                )}

                {checkStats && !loading && <CheckResults stats={checkStats} report={checkReport} />}

                {outputText && !loading && (
                  <div className="card text-panel-box text-panel-box--output animate-fadeIn">
                    <div className="card-header-bar">
                      <span className="card-header-bar__title" style={{ display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap' }}>
                        {result?.meaning_preserved && !result.editing_note && <Check size={16} className="text-emerald" />}
                        {result?.changes.total_changes ? 'Edited text' : 'Original wording'}
                        <div className="counter-chips" style={{ marginLeft: '4px' }}>
                          <span className="chip" style={{ color: '#10b981', borderColor: 'rgba(16, 185, 129, 0.3)', fontWeight: 600 }}>
                            {result?.analysis?.after?.word_count ?? result?.rewritten_stats?.word_count ?? countProseWords(outputText, outputIsMarkdown)} words
                          </span>
                          <span className="chip">{outputText.length} chars</span>
                          {syncingAnalysis && <span className="chip">Syncing analysis…</span>}
                        </div>
                      </span>
                      <div className="card-header-actions" style={{ flexWrap: 'wrap' }}>
                        {result?.word_diff && result.word_diff.some((w) => w.type === 'insert') && (
                          <button
                            type="button"
                            className={`md-view-toggle__btn ${highlightChanges ? 'md-view-toggle__btn--active' : ''}`}
                            onClick={() => setHighlightChanges((prev) => !prev)}
                            title={highlightChanges ? 'Hide green change highlights' : 'Highlight changed text in green'}
                            aria-pressed={highlightChanges}
                          >
                            <span
                              aria-hidden="true"
                              style={{
                                width: 8,
                                height: 8,
                                borderRadius: '50%',
                                background: '#10b981',
                                display: 'inline-block',
                              }}
                            />
                            <span>{highlightChanges ? 'Changes Highlighted' : 'Highlight Changes'}</span>
                          </button>
                        )}
                        {outputIsMarkdown && (
                          <div className="md-view-toggle" role="group" aria-label="Output view mode">
                            <button
                              type="button"
                              className={`md-view-toggle__btn ${outputViewMode === 'wysiwyg' ? 'md-view-toggle__btn--active' : ''}`}
                              onClick={() => setOutputViewMode('wysiwyg')}
                              title="Show rendered WYSIWYG output"
                            >
                              <Eye size={12} />
                              <span>WYSIWYG</span>
                            </button>
                            <button
                              type="button"
                              className={`md-view-toggle__btn ${outputViewMode === 'raw' ? 'md-view-toggle__btn--active' : ''}`}
                              onClick={() => setOutputViewMode('raw')}
                              title="Show raw Markdown output"
                            >
                              <Code2 size={12} />
                              <span>Markdown</span>
                            </button>
                          </div>
                        )}
                        {(isMarkdownUpload || outputIsMarkdown) && (
                          <button
                            type="button"
                            className="md-download-btn"
                            onClick={() => handleDownloadMarkdown(outputText)}
                            title={`Download ${getMarkdownDownloadFilename(uploadedFileName)}`}
                            aria-label="Download Markdown file"
                          >
                            <Download size={14} />
                            <span>Download .md</span>
                          </button>
                        )}
                        <button
                          type="button"
                          className="card-header-action-btn"
                          onClick={() => handleCopy(outputText)}
                          title={copied ? "Copied!" : "Copy text"}
                          aria-label={copied ? "Text copied" : "Copy humanized text"}
                        >
                          {copied ? (
                            <Check size={16} className="text-emerald" />
                          ) : (
                            <Copy size={16} />
                          )}
                        </button>
                        <button
                          type="button"
                          className="card-header-action-btn"
                          onClick={() => handleDownload(outputIsMarkdown && outputViewMode === 'wysiwyg' ? stripMarkdown(outputText) : outputText)}
                          title={outputIsMarkdown && outputViewMode === 'wysiwyg' ? "Download plain text (.txt)" : "Download text (.txt)"}
                          aria-label="Download humanized plain text"
                        >
                          <Download size={16} />
                        </button>
                      </div>
                    </div>

                    {result && (result.editing_note || !result.meaning_preserved) && (
                      <div role="status" style={{ padding: '16px 20px 0', fontSize: '0.9rem', lineHeight: 1.5, color: 'var(--text-secondary)' }}>
                        {result.editing_note} {!result.meaning_preserved && result.meaning_reason}
                      </div>
                    )}

                    <div className="output-text-content">
                      <RenderErrorBoundary
                        resetKey={outputText.slice(0, 80) + ':' + outputText.length + ':' + outputViewMode}
                        fallback={
                          <div
                            style={{
                              whiteSpace: 'pre-wrap',
                              fontFamily: 'var(--font-body, "Inter", sans-serif)',
                              fontSize: '0.95rem',
                              lineHeight: '1.7',
                              color: 'var(--text-primary, #F8FAFC)',
                            }}
                          >
                            {outputText}
                          </div>
                        }
                      >
                        {outputIsMarkdown && outputViewMode === 'wysiwyg' ? (
                          <MarkdownRenderer content={outputText} />
                        ) : highlightChanges && result?.word_diff?.length ? (
                          <HighlightedOutputText
                            text={outputText}
                            wordDiff={result.word_diff}
                            style={{
                              fontFamily: 'var(--font-body, "Inter", sans-serif)',
                              fontSize: '0.95rem',
                              lineHeight: '1.7',
                              color: 'var(--text-primary, #F8FAFC)',
                            }}
                          />
                        ) : (
                          <div
                            style={{
                              whiteSpace: 'pre-wrap',
                              fontFamily: 'var(--font-body, "Inter", sans-serif)',
                              fontSize: '0.95rem',
                              lineHeight: '1.7',
                              color: 'var(--text-primary, #F8FAFC)',
                            }}
                          >
                            {outputText}
                          </div>
                        )}
                      </RenderErrorBoundary>
                    </div>

                    <div className="card-footer-bar">
                      <div className="counter-chips">
                        <span className="chip" style={{ color: '#10b981', fontWeight: 600 }}>
                          {result?.analysis?.after?.word_count ?? result?.rewritten_stats?.word_count ?? countProseWords(outputText, outputIsMarkdown)} words
                        </span>
                        <span className="chip">{outputText.length} chars</span>
                      </div>
                      <div style={{ display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap' }}>
                        <button
                          type="button"
                          className="diff-copy-btn"
                          onClick={handleRunDeepAnalysis}
                          disabled={loadingDeepReport}
                        >
                          {loadingDeepReport ? <Loader2 size={12} className="spinner-animate" /> : <Gauge size={12} />}
                          <span>{loadingDeepReport ? 'Analyzing…' : deepReport ? 'Refresh 4-Stage Report' : '4-Stage Quality Report'}</span>
                        </button>
                        {outputIsMarkdown && (
                          <button
                            type="button"
                            className="diff-copy-btn"
                            onClick={() => handleCopy(stripMarkdown(outputText))}
                            title="Copy plain text without Markdown symbols"
                          >
                            <Copy size={12} />
                            <span>Copy Plain Text</span>
                          </button>
                        )}
                        {(isMarkdownUpload || outputIsMarkdown) && (
                          <button
                            type="button"
                            className="md-download-btn"
                            onClick={() => handleDownloadMarkdown(outputText)}
                          >
                            <Download size={14} />
                            <span>Download .md</span>
                          </button>
                        )}
                      </div>
                    </div>


                    <div style={{ padding: '14px 20px 20px 20px' }}>
                      <RenderErrorBoundary
                        resetKey={outputText.slice(0, 80) + ':' + outputText.length + ':diff'}
                        fallback={
                          <p style={{ margin: 0, fontSize: '0.88rem', color: 'var(--text-secondary, #94a3b8)' }}>
                            Detailed diff view could not render for this formatting. Your input and rewritten text are preserved above.
                          </p>
                        }
                      >
                        <DiffView
                          wordDiff={result ? result.word_diff : []}
                          original={result?.original_text ?? inputText}
                          rewritten={outputText}
                          isMarkdown={outputIsMarkdown}
                          sentenceChanges={result?.sentence_changes ?? []}
                          paragraphChanges={result?.paragraph_changes ?? []}
                          onToggleSentence={handleToggleSentence}
                          onToggleParagraph={handleToggleParagraph}
                          onRequestAlternatives={handleRequestAlternatives}
                          onApplySentenceAlternative={handleApplySentenceAlternative}
                        />
                      </RenderErrorBoundary>
                    </div>

                    {activeDetectorReport && (
                      <DetectorCheckPanel
                        report={activeDetectorReport}
                        checking={checkingDetectors}
                        retrying={retryingHumanize}
                        statusMessage={detectorStatusMsg}
                        onRunLiveCheck={handleRunLiveDetectorCheck}
                        onRetryHumanize={handleRetryHumanize}
                      />
                    )}

                    {deepReport && <DeepAnalysisDashboard report={deepReport} />}
                  </div>
                )}

                {/* Error Banner */}
                {error && (
                  <div style={{
                    padding: '16px 20px',
                    borderRadius: '14px',
                    background: 'rgba(244, 63, 94, 0.08)',
                    border: '1px solid rgba(244, 63, 94, 0.28)',
                    backdropFilter: 'blur(16px)',
                    display: 'flex',
                    alignItems: 'flex-start',
                    gap: '14px',
                    boxShadow: '0 8px 30px rgba(0,0,0,0.3)',
                  }} role="alert">
                    <div style={{
                      width: '34px',
                      height: '34px',
                      borderRadius: '10px',
                      background: 'rgba(244, 63, 94, 0.15)',
                      border: '1px solid rgba(244, 63, 94, 0.3)',
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'center',
                      color: '#f43f5e',
                      flexShrink: 0,
                    }}>
                      <AlertTriangle size={17} />
                    </div>
                    <div style={{ flex: 1, minWidth: 0 }}>
                      <div style={{ fontSize: '0.8rem', fontWeight: 700, color: '#f43f5e', marginBottom: '2px' }}>
                        {isLimitError || error.toLowerCase().includes('limit reached') || error.toLowerCase().includes('allows up to') || error.toLowerCase().includes('upgrade')
                          ? 'Plan Limit Reached'
                          : 'Notice'}
                      </div>
                      <p style={{ margin: 0, fontSize: '0.88rem', color: '#e2e8f0', lineHeight: 1.45 }}>{error}</p>
                      {(isLimitError || error.toLowerCase().includes('limit reached') || error.toLowerCase().includes('allows up to') || error.toLowerCase().includes('upgrade')) && (
                        <button
                          type="button"
                          onClick={() => setActiveMenu('plans')}
                          style={{
                            marginTop: '10px',
                            padding: '6px 14px',
                            borderRadius: '8px',
                            background: 'linear-gradient(135deg, #0284c7 0%, #2563eb 100%)',
                            color: '#ffffff',
                            fontWeight: 700,
                            fontSize: '0.78rem',
                            border: 'none',
                            cursor: 'pointer',
                            display: 'flex',
                            alignItems: 'center',
                            gap: '4px',
                            boxShadow: '0 4px 12px rgba(37, 99, 235, 0.3)',
                          }}
                        >
                          Upgrade Plan <ArrowRight size={13} />
                        </button>
                      )}
                    </div>
                  </div>
                )}
              </div>

              <div className="content-column-right writing-report">
                <QualityPanel result={result} check={checkStats} loading={loading} />
              </div>
            </div>
          </div>
        )}
      </div>
    </main>

    {/* ── Daily Plan Limit Reached Modal Popup ──────────────────────── */}
    {isLimitError && (
      <div style={{
        position: 'fixed',
        top: 0,
        left: 0,
        right: 0,
        bottom: 0,
        background: 'rgba(0, 0, 0, 0.65)',
        backdropFilter: 'blur(8px)',
        zIndex: 99999,
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        padding: '20px'
      }}>
        <div style={{
          background: 'var(--bg-card)',
          border: '1px solid var(--border-subtle)',
          boxShadow: '0 25px 70px rgba(0, 0, 0, 0.35)',
          borderRadius: '24px',
          padding: '36px 32px 28px',
          maxWidth: '480px',
          width: '100%',
          display: 'flex',
          flexDirection: 'column',
          position: 'relative'
        }}>
          {/* Close button */}
          <button
            type="button"
            onClick={() => { setIsLimitError(false); setError(null); }}
            style={{
              position: 'absolute',
              top: '20px',
              right: '20px',
              background: 'var(--bg-secondary)',
              border: '1px solid var(--border-subtle)',
              borderRadius: '50%',
              width: '34px',
              height: '34px',
              color: 'var(--text-tertiary)',
              cursor: 'pointer',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              transition: 'all 0.2s ease'
            }}
          >
            <X size={16} />
          </button>

          {/* Top circular icon badge */}
          <div style={{
            width: '64px',
            height: '64px',
            borderRadius: '50%',
            background: 'rgba(239, 68, 68, 0.12)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            margin: '0 auto 20px',
            color: '#f43f5e'
          }}>
            <Gauge size={30} />
          </div>

          {/* Modal Header */}
          <h3 style={{
            fontSize: '1.45rem',
            fontWeight: 800,
            color: 'var(--text-primary)',
            margin: '0 0 10px',
            textAlign: 'center',
            fontFamily: 'var(--font-heading)'
          }}>
            Daily plan limit reached
          </h3>

          {/* Subtitle */}
          <p style={{
            fontSize: '0.92rem',
            color: 'var(--text-secondary)',
            lineHeight: 1.5,
            margin: '0 0 24px',
            textAlign: 'center'
          }}>
            {user?.plan === 'pro'
              ? "You've used all 80 humanizations available on the Pro plan today. Upgrade your plan to continue."
              : user?.plan === 'plus'
              ? "You've used all 30 humanizations available on the Plus plan today. Upgrade your plan to continue."
              : user?.plan === 'enterprise'
              ? "You've used all 250 humanizations available on the Enterprise plan today. Please try again tomorrow."
              : "You've used all 10 humanizations available on the free plan today. Upgrade your plan to continue."
            }
          </p>

          {/* Limit info box */}
          <div style={{
            background: 'var(--bg-secondary)',
            border: '1px solid var(--border-subtle)',
            borderRadius: '16px',
            padding: '16px 20px',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            margin: '0 0 24px',
            gap: '12px'
          }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: '14px' }}>
              <div style={{
                width: '42px',
                height: '42px',
                borderRadius: '50%',
                background: 'rgba(239, 68, 68, 0.12)',
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
                color: '#f43f5e',
                flexShrink: 0
              }}>
                <Calendar size={20} />
              </div>
              <div style={{ display: 'flex', flexDirection: 'column', gap: '2px', textAlign: 'left' }}>
                <span style={{ fontWeight: 700, fontSize: '0.92rem', color: 'var(--text-primary)' }}>
                  {user?.plan ? `${user.plan.charAt(0).toUpperCase() + user.plan.slice(1)} plan limit` : 'Free plan limit'}
                </span>
                <span style={{ fontSize: '0.82rem', color: 'var(--text-tertiary)' }}>
                  {user?.plan === 'pro' ? '80 humanizations per day' : user?.plan === 'plus' ? '30 humanizations per day' : user?.plan === 'enterprise' ? '250 humanizations per day' : '10 humanizations per day'}
                </span>
              </div>
            </div>
            <span style={{
              background: 'rgba(239, 68, 68, 0.15)',
              color: '#f43f5e',
              fontSize: '0.78rem',
              fontWeight: 700,
              padding: '6px 14px',
              borderRadius: '20px',
              whiteSpace: 'nowrap'
            }}>
              Limit reached
            </span>
          </div>

          {/* Buttons row */}
          <div style={{
            display: 'grid',
            gridTemplateColumns: '1fr 1fr',
            gap: '12px',
            margin: '0 0 20px'
          }}>
            <button
              type="button"
              onClick={() => { setIsLimitError(false); setError(null); }}
              style={{
                padding: '14px',
                borderRadius: '12px',
                background: 'var(--bg-card)',
                border: '1px solid var(--border-subtle)',
                color: 'var(--text-primary)',
                fontWeight: 700,
                fontSize: '0.9rem',
                cursor: 'pointer',
                transition: 'all 0.2s ease'
              }}
            >
              Maybe tomorrow
            </button>

            <button
              type="button"
              onClick={() => { setIsLimitError(false); setError(null); setActiveMenu('plans'); }}
              style={{
                padding: '14px',
                borderRadius: '12px',
                background: '#2563eb',
                color: '#ffffff',
                fontWeight: 700,
                fontSize: '0.9rem',
                border: 'none',
                cursor: 'pointer',
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
                gap: '8px',
                boxShadow: '0 4px 16px rgba(37, 99, 235, 0.35)',
                transition: 'all 0.2s ease'
              }}
            >
              Upgrade plan <ArrowRight size={16} />
            </button>
          </div>

          {/* Subtext */}
          <div style={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            gap: '6px',
            fontSize: '0.8rem',
            color: 'var(--text-tertiary)'
          }}>
            <ShieldCheck size={15} color="#10b981" />
            <span>Upgrade anytime. Cancel anytime.</span>
          </div>
        </div>
      </div>
    )}
  </div>
);
}
