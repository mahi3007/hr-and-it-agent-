import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { AllyRobotCanvas, RobotPose } from '../components/AllyRobotCanvas';

function clamp(v: number) {
  return Math.min(1, Math.max(0, v));
}

function sectionProgress(el: HTMLElement | null) {
  if (!el) return 0;
  const r = el.getBoundingClientRect();
  return clamp(-r.top / Math.max(1, r.height - window.innerHeight));
}

const REVEAL_WORDS =
  'Employees ask. Ally reads your policies, checks only their own record, and answers with the page it used. No queue, no guessing, no leaked data.'.split(
    ' ',
  );

export const LandingPage: React.FC = () => {
  const [activeNav, setActiveNav] = useState<'top' | 'hs' | 'zoom' | 'fin'>('top');
  const rootRef = useRef<HTMLDivElement | null>(null);
  const heroRef = useRef<HTMLElement | null>(null);
  const revRef = useRef<HTMLElement | null>(null);
  const rvTextRef = useRef<HTMLParagraphElement | null>(null);
  const zmRef = useRef<HTMLElement | null>(null);
  const dkRef = useRef<HTMLDivElement | null>(null);
  const hsRef = useRef<HTMLElement | null>(null);
  const trRef = useRef<HTMLDivElement | null>(null);
  const finRef = useRef<HTMLElement | null>(null);

  // Trigger smooth masked line-reveal animations on mount + scroll!
  // Delaying hero reveal via double-rAF + short timeout guarantees the initial
  // `translateY(112%) opacity: 0` frame actually paints before animating in smoothly.
  useEffect(() => {
    let raf1 = 0;
    let raf2 = 0;
    const heroEls = heroRef.current?.querySelectorAll('.ally-ln, .ally-fade') || [];
    const timer = window.setTimeout(() => {
      raf1 = requestAnimationFrame(() => {
        raf2 = requestAnimationFrame(() => {
          heroEls.forEach((el) => el.classList.add('in'));
        });
      });
    }, 90);

    const scrollEls = Array.from(document.querySelectorAll('.ally-ln, .ally-fade')).filter(
      (el) => !heroRef.current?.contains(el),
    );
    const io = new IntersectionObserver(
      (entries) => {
        entries.forEach((e) => {
          if (e.isIntersecting) e.target.classList.add('in');
        });
      },
      { threshold: 0.2 },
    );
    scrollEls.forEach((el) => io.observe(el));

    return () => {
      window.clearTimeout(timer);
      cancelAnimationFrame(raf1);
      cancelAnimationFrame(raf2);
      io.disconnect();
    };
  }, []);

  // Track active pill nav highlight on scroll
  useEffect(() => {
    const onScroll = () => {
      const mid = window.innerHeight / 2;
      const sections: ['top' | 'zoom' | 'hs' | 'fin', HTMLElement | null][] = [
        ['fin', finRef.current],
        ['hs', hsRef.current],
        ['zoom', zmRef.current],
        ['top', heroRef.current],
      ];
      for (const [id, el] of sections) {
        if (!el) continue;
        const r = el.getBoundingClientRect();
        if (r.top <= mid && r.bottom > mid) {
          setActiveNav(id);
          return;
        }
      }
    };
    window.addEventListener('scroll', onScroll, { passive: true });
    onScroll();
    return () => window.removeEventListener('scroll', onScroll);
  }, []);

  const scrollTo = (id: 'top' | 'hs' | 'zoom' | 'fin') => {
    setActiveNav(id);
    const map: Record<typeof id, HTMLElement | null> = {
      top: heroRef.current,
      hs: hsRef.current,
      zoom: zmRef.current,
      fin: finRef.current,
    };
    const el = map[id];
    if (el) {
      window.scrollTo({ top: el.getBoundingClientRect().top + window.scrollY, behavior: 'smooth' });
    }
  };

  // Exact scroll-driven choreography from ally-robot-site.html
  const handleScrollPose = useCallback((): RobotPose => {
    const mid = window.innerHeight / 2;
    const revEl = revRef.current;
    const zmEl = zmRef.current;
    const hsEl = hsRef.current;
    const finEl = finRef.current;

    // 1. Word-by-word opacity reveal
    if (revEl && rvTextRef.current) {
      const rp = clamp((window.innerHeight * 0.8 - revEl.getBoundingClientRect().top) / (revEl.offsetHeight * 0.7));
      const spans = rvTextRef.current.querySelectorAll<HTMLSpanElement>('.rw');
      const n = spans.length;
      spans.forEach((s, i) => {
        s.style.opacity = String(0.13 + 0.87 * clamp(rp * (n + 5) - i - 2));
      });
    }

    // 2. Horizontal card track translate3d
    if (hsEl && trRef.current) {
      const tw = Math.max(0, trRef.current.scrollWidth - window.innerWidth + window.innerWidth * 0.08);
      trRef.current.style.transform = `translate3d(${-sectionProgress(hsEl) * tw}px, 0, 0)`;
    }

    // 3. [data-sp] parallax across hero headlines, blur blobs, and floating pills
    if (rootRef.current) {
      rootRef.current.querySelectorAll<HTMLElement>('[data-sp]').forEach((el) => {
        const parent = el.parentElement;
        if (!parent) return;
        const r = parent.getBoundingClientRect();
        const speed = parseFloat(el.dataset.sp || '0');
        const dy = ((r.top + r.height / 2 - window.innerHeight / 2) * speed).toFixed(1);
        el.style.transform = `translate3d(0, ${dy}px, 0)`;
      });
    }

    // 4. Circular dark zoom reveal + giant robot visor zoom
    // `.ally-dk` is `position: fixed; z-index: 20` so it escapes `.ally-pin`'s sticky
    // stacking context and cleanly expands OVER the `z-[10]` zoomed 3D robot visor.
    if (zmEl && dkRef.current) {
      const zr = zmEl.getBoundingClientRect();
      const inZoom = zr.top <= mid && zr.bottom > mid;
      const p = sectionProgress(zmEl);
      const q = inZoom ? clamp((p - 0.5) / 0.5) : 0;
      dkRef.current.style.clipPath = `circle(${q * q * 150}% at 50% 48%)`;
      if (inZoom) {
        const ts = 0.95 + p * p * 9;
        return { x: 0, y: -0.2 * ts, scale: ts, rotY: 0 };
      }
    }

    // 5. Robot pose per active section (exact ally-robot-site.html data-r coordinates)
    if (hsEl) {
      const hr = hsEl.getBoundingClientRect();
      if (hr.top <= mid && hr.bottom > mid) {
        return { x: 0, y: 0, scale: 0.001, rotY: 0 };
      }
    }
    if (finEl) {
      const fr = finEl.getBoundingClientRect();
      if (fr.top <= mid && fr.bottom > mid) {
        return { x: 3.2, y: 0.05, scale: 0.78, rotY: -0.42 };
      }
    }
    if (revEl) {
      const rr = revEl.getBoundingClientRect();
      if (rr.top <= mid && rr.bottom > mid) {
        return { x: -3.2, y: -0.1, scale: 0.78, rotY: 0.7 };
      }
    }
    return { x: 0, y: -0.1, scale: 0.98, rotY: 0 };
  }, []);

  return (
    <div ref={rootRef} className="ally-site relative bg-[#eeeef4] text-[#0b0b10] min-h-screen overflow-x-clip">
      <AllyRobotCanvas
        pose={{ x: 0, y: -0.1, scale: 0.98, rotY: 0 }}
        onScrollPose={handleScrollPose}
      />

      {/* Exact Pill Navigation */}
      <nav className="ally-nav">
        <Link to="/" className="ally-logo" onClick={() => scrollTo('top')}>
          <i />
          Ally
        </Link>

        <div className="ally-pill">
          <a
            href="#top"
            className={activeNav === 'top' ? 'on' : ''}
            onClick={(e) => {
              e.preventDefault();
              scrollTo('top');
            }}
          >
            Home
          </a>
          <a
            href="#hs"
            className={activeNav === 'hs' ? 'on' : ''}
            onClick={(e) => {
              e.preventDefault();
              scrollTo('hs');
            }}
          >
            Features
          </a>
          <a
            href="#zoom"
            className={activeNav === 'zoom' ? 'on' : ''}
            onClick={(e) => {
              e.preventDefault();
              scrollTo('zoom');
            }}
          >
            Security
          </a>
          <a
            href="#fin"
            className={activeNav === 'fin' ? 'on' : ''}
            onClick={(e) => {
              e.preventDefault();
              scrollTo('fin');
            }}
          >
            Support
          </a>
        </div>

        <div className="ally-nav-right">
          <Link to="/admin/login" className="nav-link hidden sm:inline">
            Admin
          </Link>
          <Link to="/login" className="nav-link">
            Login
          </Link>
          <Link to="/signup" className="btn-ally !py-2 !px-4 !rounded-full !text-[13.5px]">
            Sign Up
          </Link>
        </div>
      </nav>

      {/* Hero Section */}
      <header ref={heroRef} id="top" className="ally-hero">
        <span className="ally-mk ally-fade" style={{ '--d': '0.02s' } as React.CSSProperties}>
          (01)
        </span>
        <h1 className="ally-t1" data-sp="-0.12">
          <span className="ally-ln" style={{ '--d': '0.08s' } as React.CSSProperties}>
            <i>FRIENDLY</i>
          </span>
          <span className="ally-ln" style={{ '--d': '0.24s' } as React.CSSProperties}>
            <i>HR &amp; IT</i>
          </span>
        </h1>
        <h1 className="ally-t2" data-sp="0.1">
          <span className="ally-ln" style={{ '--d': '0.42s' } as React.CSSProperties}>
            <i>HELPDESK</i>
          </span>
          <span className="ally-ln" style={{ '--d': '0.58s' } as React.CSSProperties}>
            <i>ASSISTANT</i>
          </span>
        </h1>

        <div className="ally-stats ally-fade" style={{ '--d': '0.52s' } as React.CSSProperties}>
          <div className="ally-av">
            <i style={{ background: '#f5a97f' }} />
            <i style={{ background: '#7a5af5' }} />
            <i style={{ background: '#3bc9b3' }} />
          </div>
          <b>18,732</b>
          <span>employees helped</span>
          <b>3,256,789</b>
          <span>questions answered</span>
        </div>

        {/* Full-width White Marquee Bar — sits cleanly BEHIND the z-10 3D robot! */}
        <div className="ally-tick ally-fade" style={{ '--d': '0.35s' } as React.CSSProperties}>
          <div className="ally-marquee">
            {Array.from({ length: 2 }).map((_, i) => (
              <React.Fragment key={i}>
                <span>3,256,789</span>
                <u>//</u>
                <span>
                  ANSWERS CITED <em>100%</em>
                </span>
                <u>//</u>
                <span>LEAVE CHECKS</span>
                <u>//</u>
                <span>
                  VPN FIXES <em>18,732</em>
                </span>
                <u>//</u>
                <span>PASSWORD RESETS</span>
                <u>//</u>
              </React.Fragment>
            ))}
          </div>
        </div>

        <div className="ally-sub ally-fade" style={{ '--d': '0.68s' } as React.CSSProperties}>
          <p>Friendly HR and IT support that answers from your policies while your team rests.</p>
          <small>Always cites its source.</small>
          <Link to="/signup" className="btn-ally big">
            Automate support <b>→</b>
          </Link>
        </div>
      </header>

      {/* Word-by-Word Scroll Reveal */}
      <section ref={revRef} className="ally-rev">
        <p ref={rvTextRef}>
          {REVEAL_WORDS.map((w, i) => (
            <span key={i} className="rw">
              {w}{' '}
            </span>
          ))}
        </p>
      </section>

      {/* Sticky Zoom Into Visor + Dark Security Reveal */}
      <section ref={zmRef} id="zoom" className="ally-tall ally-zoom">
        <div className="ally-pin">
          <h2>
            <span className="ally-ln">
              <i>LOOK CLOSER.</i>
            </span>
          </h2>
        </div>
      </section>

      {/* Fixed dark circular reveal overlay (sits at z-20 above the z-10 zoomed robot visor) */}
      <div ref={dkRef} className="ally-dk">
        <h2>
          Behind the visor, <span>a careful agent.</span>
        </h2>
        <div className="ally-cols">
          <div>
            <b>It screens first</b>
            Prompt tricks and off-topic asks stop at the door.
          </div>
          <div>
            <b>It reads your files</b>
            Every policy answer names the document and page.
          </div>
          <div>
            <b>It stays in your lane</b>
            Only your own leave and tickets, read-only.
          </div>
        </div>
      </div>

      {/* Sticky Horizontal Card Showcase */}
      <section ref={hsRef} id="hs" className="ally-tall ally-hs">
        <div className="ally-pin">
          <div ref={trRef} className="ally-track">
            <h2 className="ally-ttl">
              <span className="ally-ln">
                <i>WHAT</i>
              </span>
              <span className="ally-ln">
                <i>ALLY</i>
              </span>
              <span className="ally-ln">
                <i>DOES</i>
              </span>
            </h2>

            <div className="ally-card ally-c1">
              <div>
                <h3>Policy answers</h3>
                <p>Leave, remote work, benefits. With the source.</p>
              </div>
              <div className="ally-bub me">Can I carry leave over?</div>
              <div className="ally-bub">Up to 5 days. Leave Policy, p.2 §3.1</div>
            </div>

            <div className="ally-card ally-c2">
              <div>
                <h3>Your leave, instantly</h3>
                <p>Pulled live from your own record.</p>
              </div>
              <div className="ally-num">
                14<span style={{ fontSize: '0.2em', letterSpacing: 0 }}> of 24 days</span>
              </div>
            </div>

            <div className="ally-card ally-c3">
              <div>
                <h3>Say it out loud</h3>
                <p>Voice in, voice out, same safety checks.</p>
              </div>
              <div className="ally-bars">
                <i />
                <i style={{ animationDelay: '-0.2s' }} />
                <i style={{ animationDelay: '-0.5s' }} />
                <i style={{ animationDelay: '-0.8s' }} />
                <i style={{ animationDelay: '-0.3s' }} />
                <i style={{ animationDelay: '-0.6s' }} />
                <i style={{ animationDelay: '-0.1s' }} />
                <i style={{ animationDelay: '-0.9s' }} />
              </div>
            </div>

            <div className="ally-card ally-c4">
              <div>
                <h3>Tickets you confirm</h3>
                <p>Ally drafts it. You press yes.</p>
              </div>
              <div className="ally-bub" style={{ background: '#eeeef4' }}>
                Laptop not connecting to Wi-Fi
                <br />
                <b>Create IT ticket?</b>
              </div>
              <Link to="/signup" className="btn-ally" style={{ alignSelf: 'flex-start' }}>
                Yes, create it
              </Link>
            </div>

            <div className="ally-card ally-c5">
              <div>
                <h3>Locked down</h3>
                <p>Five checks between a message and your data.</p>
              </div>
              <div className="ally-lay">
                <div style={{ '--i': 0 } as React.CSSProperties}>Input screening</div>
                <div style={{ '--i': 1 } as React.CSSProperties}>Topic check</div>
                <div style={{ '--i': 2 } as React.CSSProperties}>Sign-in scope</div>
                <div style={{ '--i': 3 } as React.CSSProperties}>Read-only database</div>
                <div style={{ '--i': 4 } as React.CSSProperties}>Redacted output</div>
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* Final CTA with Parallax Blobs, Solid Purple Sphere, and Floating Pills */}
      <section ref={finRef} id="fin" className="ally-fin">
        <div
          className="ally-fl"
          data-sp="0.12"
          style={{ width: '46vw', height: '46vw', background: '#ffd5ec', left: '-14vw', top: '8vh', filter: 'blur(30px)' }}
        />
        <div
          className="ally-fl"
          data-sp="-0.1"
          style={{ width: '34vw', height: '34vw', background: '#c9ffe4', right: '-8vw', bottom: '2vh', filter: 'blur(24px)' }}
        />
        <div
          className="ally-fl"
          data-sp="0.2"
          style={{ width: '16vw', height: '16vw', background: '#8b5cf6', opacity: 0.9, left: '16vw', bottom: '10vh' }}
        />
        <div className="ally-fp" data-sp="0.25" style={{ left: '8vw', top: '24vh' }}>
          Leave Policy · p.2
        </div>
        <div className="ally-fp" data-sp="-0.2" style={{ right: '9vw', top: '20vh' }}>
          14 days left
        </div>
        <div className="ally-fp" data-sp="0.32" style={{ left: '14vw', bottom: '14vh' }}>
          Blocked ✓
        </div>

        <div>
          <h2>
            <span className="ally-ln">
              <i>YOUR TEAM’S</i>
            </span>
            <span className="ally-ln" style={{ '--d': '0.15s' } as React.CSSProperties}>
              <i>NEW FAVOURITE</i>
            </span>
            <span className="ally-ln" style={{ '--d': '0.3s' } as React.CSSProperties}>
              <i>COWORKER.</i>
            </span>
          </h2>
          <div className="row">
            <Link to="/signup" className="btn-ally big">
              Start free <b>→</b>
            </Link>
            <Link to="/login" className="btn-ally gh big" style={{ paddingRight: '26px' }}>
              Login
            </Link>
            <Link to="/admin/login" className="btn-ally dk big" style={{ paddingRight: '26px' }}>
              Admin Portal
            </Link>
          </div>
        </div>
      </section>

      <footer className="ally-footer">
        <span>Ally · HR and IT helpdesk (RAG · MCP · LangGraph · LangSmith · monday.com)</span>
        <span>Answers cite sources. Check important decisions with HR.</span>
      </footer>
    </div>
  );
};
