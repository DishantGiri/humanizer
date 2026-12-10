'use client';

import React, { useState } from 'react';
import {
  Globe,
  RotateCcw,
  Save,
  Loader2,
  FileCode,
  Heading,
  Sliders,
  Share2,
  Code2,
  CheckCircle2,
  AlertTriangle,
  Plus,
  ExternalLink,
  Search,
} from 'lucide-react';
import {
  updateAdminPageSeo,
  resetAdminPageSeo,
  type PageSeoSettings,
} from '@/lib/api';
import { toast } from '@/components/Toast';

interface SeoSectionProps {
  token: string;
  seoPages: PageSeoSettings[];
  selectedPageSlug: string;
  loading: boolean;
  onSelectPage: (slug: string) => void;
  onSeoPagesChange: React.Dispatch<React.SetStateAction<PageSeoSettings[]>>;
  seoForm: Partial<PageSeoSettings>;
  onSeoFormChange: React.Dispatch<React.SetStateAction<Partial<PageSeoSettings>>>;
}

const SCHEMA_TEMPLATES: Record<string, string> = {
  SoftwareApplication: JSON.stringify(
    {
      '@context': 'https://schema.org',
      '@type': 'SoftwareApplication',
      name: 'CloakWriter',
      operatingSystem: 'All',
      applicationCategory: 'UtilitiesApplication',
      offers: { '@type': 'Offer', price: '0', priceCurrency: 'USD' },
      aggregateRating: { '@type': 'AggregateRating', ratingValue: '4.9', ratingCount: '1420' },
      description: 'Convert AI text into undetectable human writing that passes every AI detector.',
    },
    null,
    2
  ),
  WebApplication: JSON.stringify(
    {
      '@context': 'https://schema.org',
      '@type': 'WebApplication',
      name: 'CloakWriter Humanizer Dashboard',
      applicationCategory: 'BusinessApplication',
      operatingSystem: 'All',
      offers: { '@type': 'Offer', price: '0', priceCurrency: 'USD' },
    },
    null,
    2
  ),
  Organization: JSON.stringify(
    {
      '@context': 'https://schema.org',
      '@type': 'Organization',
      name: 'CloakWriter',
      url: 'https://cloakwriter.app',
      logo: 'https://cloakwriter.app/logo.png',
      sameAs: ['https://twitter.com/cloakwriter'],
    },
    null,
    2
  ),
  FAQPage: JSON.stringify(
    {
      '@context': 'https://schema.org',
      '@type': 'FAQPage',
      mainEntity: [
        {
          '@type': 'Question',
          name: 'Does CloakWriter bypass Turnitin and GPTZero?',
          acceptedAnswer: {
            '@type': 'Answer',
            text: 'Yes, CloakWriter uses advanced human linguistic remodeling to achieve undetectable scores on Turnitin, GPTZero, CopyLeaks, and Originality.ai.',
          },
        },
      ],
    },
    null,
    2
  ),
  Product: JSON.stringify(
    {
      '@context': 'https://schema.org',
      '@type': 'Product',
      name: 'CloakWriter Plus Plan',
      description: 'Advanced AI text humanizer with 30 rewrites/day and 1,000 words per input.',
      brand: { '@type': 'Brand', name: 'CloakWriter' },
      offers: {
        '@type': 'Offer',
        price: '1.00',
        priceCurrency: 'USD',
        availability: 'https://schema.org/InStock',
      },
    },
    null,
    2
  ),
};

export default function SeoSection({
  token,
  seoPages,
  selectedPageSlug,
  loading,
  onSelectPage,
  onSeoPagesChange,
  seoForm,
  onSeoFormChange,
}: SeoSectionProps) {
  const [seoSaving, setSeoSaving] = useState(false);
  const [activeSubSection, setActiveSubSection] = useState<'content' | 'technical' | 'social' | 'schema' | 'webmaster'>('content');
  const [serpPreviewMode, setSerpPreviewMode] = useState<'desktop' | 'mobile'>('desktop');

  const isSchemaValidJson = () => {
    if (!seoForm.schema_json || !seoForm.schema_json.trim()) return true;
    try {
      JSON.parse(seoForm.schema_json);
      return true;
    } catch {
      return false;
    }
  };

  const handleSaveSeo = async () => {
    setSeoSaving(true);
    try {
      const res = await updateAdminPageSeo(selectedPageSlug, seoForm, token);
      toast.success(`SEO settings for "${seoForm.page_name || selectedPageSlug}" saved successfully!`);
      onSeoPagesChange((prev) => prev.map((p) => (p.page_slug === selectedPageSlug ? res.seo : p)));
      onSeoFormChange({ ...res.seo });
    } catch (err) {
      toast.danger(err instanceof Error ? err.message : 'Failed to save SEO settings.');
    } finally {
      setSeoSaving(false);
    }
  };

  const handleResetSeo = async () => {
    if (!window.confirm(`Reset SEO settings for "${seoForm.page_name || selectedPageSlug}" to default optimal configuration?`)) {
      return;
    }
    setSeoSaving(true);
    try {
      const res = await resetAdminPageSeo(selectedPageSlug, token);
      toast.success('SEO settings reset to defaults.');
      onSeoPagesChange((prev) => prev.map((p) => (p.page_slug === selectedPageSlug ? res.seo : p)));
      onSeoFormChange({ ...res.seo });
    } catch (err) {
      toast.danger(err instanceof Error ? err.message : 'Failed to reset SEO settings.');
    } finally {
      setSeoSaving(false);
    }
  };

  const handleApplySchemaTemplate = (templateKey: string) => {
    const tmpl = SCHEMA_TEMPLATES[templateKey];
    if (tmpl) {
      onSeoFormChange((prev) => ({
        ...prev,
        schema_type: templateKey,
        schema_json: tmpl,
      }));
      toast.success(`Applied "${templateKey}" schema template.`);
    }
  };

  const titleLen = (seoForm.meta_title || '').length;
  const descLen = (seoForm.meta_description || '').length;

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '16px' }}>
      {/* Top Action Bar */}
      <div className="adm-panel" style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: '12px' }}>
        <div>
          <h3 className="adm-panel__title">SEO &amp; Metadata Suite</h3>
          <p className="adm-panel__desc">
            Manage meta tags, headings, OpenGraph cards, JSON-LD structured data, and crawl rules
          </p>
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
          <button
            type="button"
            className="adm-btn"
            onClick={handleResetSeo}
            disabled={seoSaving || loading}
          >
            <RotateCcw size={14} /> Reset Defaults
          </button>
          <button
            type="button"
            className="adm-btn adm-btn--primary"
            onClick={handleSaveSeo}
            disabled={seoSaving || loading}
          >
            {seoSaving ? <Loader2 size={14} className="spinner-animate" /> : <Save size={14} />}
            {seoSaving ? 'Saving...' : 'Save Configuration'}
          </button>
        </div>
      </div>

      {/* Page Selector Pills */}
      <div className="adm-chip-row">
        {seoPages.map((page) => (
          <button
            key={page.page_slug}
            type="button"
            className={`adm-chip ${selectedPageSlug === page.page_slug ? 'adm-chip--active' : ''}`}
            onClick={() => onSelectPage(page.page_slug)}
            style={{ display: 'inline-flex', alignItems: 'center', gap: '6px' }}
          >
            <FileCode size={13} />
            <span>{page.page_name}</span>
          </button>
        ))}
      </div>

      {loading ? (
        <div className="adm-panel">
          <div className="adm-empty">
            <Loader2 size={24} className="spinner-animate" />
            <span>Loading SEO configuration for {selectedPageSlug}...</span>
          </div>
        </div>
      ) : (
        <div className="adm-seo-grid">
          {/* Left: Form Editor */}
          <div className="adm-panel" style={{ display: 'flex', flexDirection: 'column', gap: '16px' }}>
            <div className="adm-segmented" style={{ width: '100%', overflowX: 'auto' }}>
              {(
                [
                  { id: 'content', label: 'Content', icon: Heading },
                  { id: 'technical', label: 'Technical', icon: Sliders },
                  { id: 'social', label: 'Social', icon: Share2 },
                  { id: 'schema', label: 'Schema', icon: Code2 },
                  { id: 'webmaster', label: 'Webmaster', icon: Globe },
                ] as const
              ).map((tab) => {
                const Icon = tab.icon;
                return (
                  <button
                    key={tab.id}
                    type="button"
                    className={`adm-segmented__btn ${activeSubSection === tab.id ? 'adm-segmented__btn--active' : ''}`}
                    onClick={() => setActiveSubSection(tab.id)}
                    style={{ display: 'inline-flex', alignItems: 'center', gap: '6px', flex: '1 0 auto', justifyContent: 'center' }}
                  >
                    <Icon size={13} /> {tab.label}
                  </button>
                );
              })}
            </div>

            {activeSubSection === 'content' && (
              <div style={{ display: 'flex', flexDirection: 'column', gap: '14px' }}>
                <div className="adm-field">
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                    <label className="adm-label" htmlFor="seo-meta-title">Meta Title (&lt;title&gt;)</label>
                    <span style={{ fontSize: '0.73rem', fontWeight: 600, color: titleLen > 60 ? 'var(--adm-rose)' : titleLen >= 30 ? 'var(--adm-emerald)' : 'var(--adm-amber)' }}>
                      {titleLen} / 60
                    </span>
                  </div>
                  <input
                    id="seo-meta-title"
                    type="text"
                    className="adm-input"
                    value={seoForm.meta_title || ''}
                    onChange={(e) => onSeoFormChange((prev) => ({ ...prev, meta_title: e.target.value }))}
                  />
                  <div className="adm-bar-track">
                    <div
                      className="adm-bar-fill"
                      style={{
                        width: `${Math.min(100, (titleLen / 60) * 100)}%`,
                        background: titleLen > 60 ? 'var(--adm-rose)' : titleLen >= 30 ? 'var(--adm-emerald)' : 'var(--adm-amber)',
                      }}
                    />
                  </div>
                </div>

                <div className="adm-field">
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                    <label className="adm-label" htmlFor="seo-meta-desc">Meta Description</label>
                    <span style={{ fontSize: '0.73rem', fontWeight: 600, color: descLen > 160 ? 'var(--adm-rose)' : descLen >= 100 ? 'var(--adm-emerald)' : 'var(--adm-amber)' }}>
                      {descLen} / 160
                    </span>
                  </div>
                  <textarea
                    id="seo-meta-desc"
                    rows={3}
                    className="adm-textarea"
                    value={seoForm.meta_description || ''}
                    onChange={(e) => onSeoFormChange((prev) => ({ ...prev, meta_description: e.target.value }))}
                  />
                  <div className="adm-bar-track">
                    <div
                      className="adm-bar-fill"
                      style={{
                        width: `${Math.min(100, (descLen / 160) * 100)}%`,
                        background: descLen > 160 ? 'var(--adm-rose)' : descLen >= 100 ? 'var(--adm-emerald)' : 'var(--adm-amber)',
                      }}
                    />
                  </div>
                </div>

                <div className="adm-field">
                  <label className="adm-label" htmlFor="seo-h1">Primary H1 Heading</label>
                  <input
                    id="seo-h1"
                    type="text"
                    className="adm-input"
                    value={seoForm.h1_title || ''}
                    onChange={(e) => onSeoFormChange((prev) => ({ ...prev, h1_title: e.target.value }))}
                  />
                </div>

                <div className="adm-field">
                  <label className="adm-label" htmlFor="seo-h2">Supporting H2 Subtitle</label>
                  <input
                    id="seo-h2"
                    type="text"
                    className="adm-input"
                    value={seoForm.h2_subtitle || ''}
                    onChange={(e) => onSeoFormChange((prev) => ({ ...prev, h2_subtitle: e.target.value }))}
                  />
                </div>

                <div className="adm-field">
                  <label className="adm-label" htmlFor="seo-keywords">Target Keywords (comma separated)</label>
                  <input
                    id="seo-keywords"
                    type="text"
                    className="adm-input"
                    value={seoForm.keywords || ''}
                    onChange={(e) => onSeoFormChange((prev) => ({ ...prev, keywords: e.target.value }))}
                  />
                </div>
              </div>
            )}

            {activeSubSection === 'technical' && (
              <div style={{ display: 'flex', flexDirection: 'column', gap: '14px' }}>
                <div className="adm-field">
                  <label className="adm-label" htmlFor="seo-canonical">Canonical URL</label>
                  <input
                    id="seo-canonical"
                    type="url"
                    className="adm-input"
                    value={seoForm.canonical_url || ''}
                    onChange={(e) => onSeoFormChange((prev) => ({ ...prev, canonical_url: e.target.value }))}
                  />
                </div>

                <div className="adm-field">
                  <label className="adm-label" htmlFor="seo-robots">Robots Directive</label>
                  <select
                    id="seo-robots"
                    className="adm-select"
                    value={seoForm.robots_index || 'index, follow'}
                    onChange={(e) => onSeoFormChange((prev) => ({ ...prev, robots_index: e.target.value }))}
                  >
                    <option value="index, follow, max-image-preview:large, max-snippet:-1">index, follow (Optimal)</option>
                    <option value="index, follow">index, follow (Standard)</option>
                    <option value="noindex, follow">noindex, follow</option>
                    <option value="noindex, nofollow">noindex, nofollow</option>
                  </select>
                </div>

                <div className="adm-field">
                  <label className="adm-label" htmlFor="seo-g-ver">Google Site Verification</label>
                  <input
                    id="seo-g-ver"
                    type="text"
                    className="adm-input"
                    value={seoForm.google_verification || ''}
                    onChange={(e) => onSeoFormChange((prev) => ({ ...prev, google_verification: e.target.value }))}
                  />
                </div>

                <div className="adm-field">
                  <label className="adm-label" htmlFor="seo-b-ver">Bing Webmaster Verification</label>
                  <input
                    id="seo-b-ver"
                    type="text"
                    className="adm-input"
                    value={seoForm.bing_verification || ''}
                    onChange={(e) => onSeoFormChange((prev) => ({ ...prev, bing_verification: e.target.value }))}
                  />
                </div>

                <div className="adm-field">
                  <label className="adm-label" htmlFor="seo-custom-head">Custom &lt;head&gt; Tags</label>
                  <textarea
                    id="seo-custom-head"
                    rows={4}
                    className="adm-seo-code"
                    value={seoForm.custom_head_tags || ''}
                    onChange={(e) => onSeoFormChange((prev) => ({ ...prev, custom_head_tags: e.target.value }))}
                  />
                </div>
              </div>
            )}

            {activeSubSection === 'social' && (
              <div style={{ display: 'flex', flexDirection: 'column', gap: '14px' }}>
                <div className="adm-field">
                  <label className="adm-label" htmlFor="seo-og-title">OpenGraph Title</label>
                  <input
                    id="seo-og-title"
                    type="text"
                    className="adm-input"
                    value={seoForm.og_title || ''}
                    onChange={(e) => onSeoFormChange((prev) => ({ ...prev, og_title: e.target.value }))}
                  />
                </div>

                <div className="adm-field">
                  <label className="adm-label" htmlFor="seo-og-desc">OpenGraph Description</label>
                  <textarea
                    id="seo-og-desc"
                    rows={3}
                    className="adm-textarea"
                    value={seoForm.og_description || ''}
                    onChange={(e) => onSeoFormChange((prev) => ({ ...prev, og_description: e.target.value }))}
                  />
                </div>

                <div className="adm-field">
                  <label className="adm-label" htmlFor="seo-og-img">OpenGraph Image URL</label>
                  <input
                    id="seo-og-img"
                    type="url"
                    className="adm-input"
                    value={seoForm.og_image || ''}
                    onChange={(e) => onSeoFormChange((prev) => ({ ...prev, og_image: e.target.value }))}
                  />
                </div>

                <div className="adm-grid-2col">
                  <div className="adm-field">
                    <label className="adm-label" htmlFor="seo-tw-card">Twitter Card</label>
                    <select
                      id="seo-tw-card"
                      className="adm-select"
                      value={seoForm.twitter_card || 'summary_large_image'}
                      onChange={(e) => onSeoFormChange((prev) => ({ ...prev, twitter_card: e.target.value }))}
                    >
                      <option value="summary_large_image">summary_large_image</option>
                      <option value="summary">summary</option>
                    </select>
                  </div>

                  <div className="adm-field">
                    <label className="adm-label" htmlFor="seo-tw-site">Twitter Handle</label>
                    <input
                      id="seo-tw-site"
                      type="text"
                      className="adm-input"
                      value={seoForm.twitter_site || '@cloakwriter'}
                      onChange={(e) => onSeoFormChange((prev) => ({ ...prev, twitter_site: e.target.value }))}
                    />
                  </div>
                </div>
              </div>
            )}

            {activeSubSection === 'schema' && (
              <div style={{ display: 'flex', flexDirection: 'column', gap: '14px' }}>
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: '8px' }}>
                  <span className="adm-label">Structured Data (application/ld+json)</span>
                  {isSchemaValidJson() ? (
                    <span className="adm-badge adm-badge--active">
                      <CheckCircle2 size={12} /> Valid JSON-LD
                    </span>
                  ) : (
                    <span className="adm-badge adm-badge--redeemed">
                      <AlertTriangle size={12} /> Invalid JSON
                    </span>
                  )}
                </div>

                <div className="adm-chip-row">
                  {Object.keys(SCHEMA_TEMPLATES).map((key) => (
                    <button
                      key={key}
                      type="button"
                      className="adm-chip"
                      onClick={() => handleApplySchemaTemplate(key)}
                      style={{ display: 'inline-flex', alignItems: 'center', gap: '4px' }}
                    >
                      <Plus size={12} /> {key}
                    </button>
                  ))}
                </div>

                <textarea
                  rows={12}
                  className="adm-seo-code"
                  value={seoForm.schema_json || ''}
                  onChange={(e) => onSeoFormChange((prev) => ({ ...prev, schema_json: e.target.value }))}
                  style={{ borderColor: !isSchemaValidJson() ? 'var(--adm-rose)' : undefined }}
                />
              </div>
            )}

            {activeSubSection === 'webmaster' && (
              <div style={{ display: 'flex', flexDirection: 'column', gap: '14px' }}>
                <div className="adm-field">
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                    <label className="adm-label" htmlFor="seo-robots-txt">robots.txt Directives</label>
                    <a
                      href="/robots.txt"
                      target="_blank"
                      rel="noreferrer"
                      style={{ fontSize: '0.75rem', color: 'var(--adm-accent)', display: 'inline-flex', alignItems: 'center', gap: '4px', textDecoration: 'none' }}
                    >
                      <ExternalLink size={12} /> /robots.txt
                    </a>
                  </div>
                  <textarea
                    id="seo-robots-txt"
                    rows={5}
                    className="adm-seo-code"
                    value={seoForm.robots_txt || ''}
                    onChange={(e) => onSeoFormChange((prev) => ({ ...prev, robots_txt: e.target.value }))}
                  />
                </div>

                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '12px', borderRadius: '8px', background: 'var(--adm-surface-subtle)', border: '1px solid var(--adm-border)' }}>
                  <div>
                    <div style={{ fontSize: '0.84rem', fontWeight: 600, color: 'var(--adm-text)' }}>Dynamic XML Sitemap</div>
                    <div style={{ fontSize: '0.75rem', color: 'var(--adm-text-muted)' }}>Live route indexing at /sitemap.xml</div>
                  </div>
                  <a href="/sitemap.xml" target="_blank" rel="noreferrer" className="adm-btn adm-btn--sm" style={{ textDecoration: 'none' }}>
                    <ExternalLink size={12} /> Open
                  </a>
                </div>

                <div className="adm-field">
                  <label className="adm-label" htmlFor="seo-hdr-scripts">Custom Header Scripts</label>
                  <textarea
                    id="seo-hdr-scripts"
                    rows={4}
                    className="adm-seo-code"
                    value={seoForm.custom_header_scripts || ''}
                    onChange={(e) => onSeoFormChange((prev) => ({ ...prev, custom_header_scripts: e.target.value }))}
                  />
                </div>

                <div className="adm-field">
                  <label className="adm-label" htmlFor="seo-ftr-scripts">Custom Footer Scripts</label>
                  <textarea
                    id="seo-ftr-scripts"
                    rows={3}
                    className="adm-seo-code"
                    value={seoForm.custom_footer_scripts || ''}
                    onChange={(e) => onSeoFormChange((prev) => ({ ...prev, custom_footer_scripts: e.target.value }))}
                  />
                </div>
              </div>
            )}
          </div>

          {/* Right: SERP & Social Card Previews */}
          <div style={{ display: 'flex', flexDirection: 'column', gap: '16px' }}>
            <div className="adm-panel" style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}>
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: '7px' }}>
                  <Search size={15} color="var(--adm-text-muted)" />
                  <span className="adm-panel__title">Search Result Preview</span>
                </div>
                <div className="adm-segmented">
                  <button
                    type="button"
                    className={`adm-segmented__btn ${serpPreviewMode === 'desktop' ? 'adm-segmented__btn--active' : ''}`}
                    onClick={() => setSerpPreviewMode('desktop')}
                  >
                    Desktop
                  </button>
                  <button
                    type="button"
                    className={`adm-segmented__btn ${serpPreviewMode === 'mobile' ? 'adm-segmented__btn--active' : ''}`}
                    onClick={() => setSerpPreviewMode('mobile')}
                  >
                    Mobile
                  </button>
                </div>
              </div>

              <div
                className="adm-serp-card"
                style={{
                  maxWidth: serpPreviewMode === 'mobile' ? '340px' : '100%',
                  margin: serpPreviewMode === 'mobile' ? '0 auto' : undefined,
                }}
              >
                <div style={{ fontSize: '0.74rem', color: 'var(--adm-text-muted)', marginBottom: '4px' }}>
                  https://cloakwriter.app{selectedPageSlug === 'home' ? '' : ` › ${selectedPageSlug}`}
                </div>
                <div style={{ fontSize: '1.05rem', color: 'var(--adm-accent)', fontWeight: 500, marginBottom: '4px', lineHeight: 1.35 }}>
                  {seoForm.meta_title || 'CloakWriter — AI Humanizer & Bypass AI Detection Engine'}
                </div>
                <div style={{ fontSize: '0.82rem', color: 'var(--adm-text-secondary)', lineHeight: 1.45 }}>
                  {seoForm.meta_description || 'Transform ChatGPT, Claude, and Gemini text into natural human-written content.'}
                </div>
              </div>
            </div>

            <div className="adm-panel" style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '7px' }}>
                <Share2 size={15} color="var(--adm-text-muted)" />
                <span className="adm-panel__title">Social Share Preview</span>
              </div>
              <div style={{ borderRadius: '10px', overflow: 'hidden', border: '1px solid var(--adm-border)', background: 'var(--adm-surface-subtle)' }}>
                <div
                  style={{
                    height: '120px',
                    background: seoForm.og_image ? `url(${seoForm.og_image}) center/cover no-repeat` : 'var(--adm-bg)',
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                    color: 'var(--adm-text-muted)',
                    fontSize: '0.8rem',
                    borderBottom: '1px solid var(--adm-border)',
                  }}
                >
                  {!seoForm.og_image && 'Social Banner (1200 × 630)'}
                </div>
                <div style={{ padding: '12px' }}>
                  <div style={{ fontSize: '0.7rem', color: 'var(--adm-text-muted)', textTransform: 'uppercase', letterSpacing: '0.05em' }}>
                    cloakwriter.app
                  </div>
                  <div style={{ fontSize: '0.88rem', fontWeight: 600, color: 'var(--adm-text)', marginTop: '2px' }}>
                    {seoForm.og_title || seoForm.meta_title || 'CloakWriter'}
                  </div>
                  <div style={{ fontSize: '0.76rem', color: 'var(--adm-text-secondary)', marginTop: '3px' }}>
                    {seoForm.og_description || seoForm.meta_description || 'Convert AI text into natural human writing.'}
                  </div>
                </div>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
