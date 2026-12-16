/* ===== Shell aplikasi: sidebar + tema ===== */
function appShell() {
  return {
    // Tema awal sudah dipasang skrip inline di <head> supaya tidak berkedip.
    dark: document.documentElement.classList.contains('dark'),
    // Status ciut disimpan di localStorage dan dicerminkan sebagai kelas
    // .sidebar-mini pada <html>, sehingga tata letak tetap benar walau
    // JavaScript belum selesai dimuat.
    sidebarCollapsed: localStorage.getItem('shroom-sidebar') === 'mini',
    init() {
      this.$watch('sidebarCollapsed', (value) => {
        document.documentElement.classList.toggle('sidebar-mini', value);
        localStorage.setItem('shroom-sidebar', value ? 'mini' : 'full');
      });
      this.$watch('dark', (value) => {
        document.documentElement.classList.toggle('dark', value);
        localStorage.setItem('shroom-theme', value ? 'dark' : 'light');
      });
    },
  };
}

/* ===== Modal Auto-Wrapper (moved from base.html) ===== */
function initializeModals(root) {
  if (!root) root = document;
  const app = root.querySelector('[data-authenticated-app]');
  if (!app) return;

  app.querySelectorAll('form[method="post"]').forEach((form, index) => {
    const action = form.getAttribute('action') || location.pathname;
    if (form.matches('[data-no-modal]') || /logout|tenant\/select|resend-verification/.test(action)) return;
    let dialog = form.closest('dialog');
    const hasFormFields = Boolean(form.querySelector('input:not([type=hidden]),select,textarea'));
    if (!dialog && !hasFormFields) return;
    const shouldWrap = !dialog;
    const submit = form.querySelector('button[type="submit"],button:not([type]),input[type="submit"]');

    // Collect validation errors
    const errors = [...form.querySelectorAll('.field-error-tooltip,.errorlist,[role="alert"],p.text-rose-600,p.text-rose-700')]
      .filter(error => !error.hasAttribute('data-validation-conditional') && !error.closest('template') && !error.hidden && error.textContent.trim());

    errors.forEach((error, errorIndex) => {
      if (error.matches('[role="alert"]') && error.parentElement?.classList.contains('purchase-line')) return;
      if (error.matches('.errorlist')) {
        const field = error.closest('div')?.querySelector('input:not([type=hidden]),select,textarea');
        const messages = [...error.querySelectorAll('li')].map(item => item.textContent.trim()).join(' ');
        if (field) { const tooltip = document.createElement('span'); tooltip.textContent = messages; error.replaceWith(tooltip); error = tooltip; }
      }
      const parentFields = error.parentElement ? [...error.parentElement.querySelectorAll('input:not([type=hidden]),select,textarea')] : [];
      const field = error.parentElement === form ? null : (parentFields.length === 1 ? parentFields[0] : error.closest('.purchase-line')?.querySelector('input:not([type=hidden]),select,textarea'));
      if (!field) return;
      error.classList.add('field-error-tooltip'); error.setAttribute('role', 'alert');
      const fieldId = field.id || `mp-field-${index}-${errorIndex}`; field.id = fieldId;
      error.id = error.id || `${fieldId}-error`; field.setAttribute('aria-invalid', 'true');
      const describedBy = new Set((field.getAttribute('aria-describedby') || '').split(/\s+/).filter(Boolean));
      describedBy.add(error.id); field.setAttribute('aria-describedby', [...describedBy].join(' ')); field.classList.add('field-invalid');
    });

    if (shouldWrap) {
      dialog = document.createElement('dialog'); dialog.className = 'mp-form-dialog'; dialog.setAttribute('aria-modal', 'true');
      form.classList.add('mp-form-dialog__body');
      // Formulir yang semula tampil inline membawa jarak/border milik tata
      // letak halaman. Modal punya padding sendiri, jadi kelas itu dibuang
      // agar semua modal seragam.
      form.classList.remove(
        'mt-3', 'mt-4', 'mt-5', 'mt-6', 'mt-7',
        'pt-3', 'pt-4', 'pt-5', 'border-t',
        'p-4', 'p-5', 'p-6', 'p-7', 'sm:p-5', 'sm:p-6', 'sm:p-7',
        'max-h-[90vh]', 'overflow-y-auto',
      );
      const close = document.createElement('button'); close.type = 'button'; close.className = 'mp-form-dialog__close'; close.setAttribute('aria-label', 'Tutup formulir'); close.textContent = '×'; close.addEventListener('click', () => dialog.close());
      const heading = document.createElement('h2'); heading.className = 'mp-form-dialog__title';
      // Judul diambil dari konteks formulir supaya tombol pemicu tetap jelas.
      const container = form.closest('section,article');
      heading.textContent = form.getAttribute('aria-label')
        || form.querySelector('h1,h2,h3')?.textContent.trim()
        || container?.querySelector('h2,h3')?.textContent.trim()
        || submit?.textContent.trim() || submit?.value || 'Formulir';
      heading.id = `mp-form-title-${index}`; dialog.setAttribute('aria-labelledby', heading.id);
      const header = document.createElement('div'); header.className = 'mp-form-dialog__header'; header.append(heading, close); form.prepend(header);
      const trigger = document.createElement('button'); trigger.type = 'button'; trigger.className = 'btn-secondary mp-form-trigger'; trigger.textContent = `Buka: ${heading.textContent}`; trigger.addEventListener('click', () => { dialog.showModal(); window.MPToast?.bringToFront(); });
      const parent = form.parentNode; parent.insertBefore(trigger, form); parent.insertBefore(dialog, form); dialog.append(form);
    }
    if (hasFormFields) prepareModalLayout(dialog, form);
    const hasErrors = errors.length > 0;
    if (hasErrors) {
      if (!dialog.open) dialog.showModal();
      const trigger = dialog.previousElementSibling;
      if (trigger?.matches('.mp-form-trigger')) trigger.hidden = true;
      window.MPToast?.show({ type: 'error', message: 'Formulir belum tersimpan. Periksa tooltip validasi pada field yang ditandai.' });
    }
    if (shouldWrap) dialog.addEventListener('close', () => { const trigger = dialog.previousElementSibling; if (trigger?.matches('.mp-form-trigger')) trigger.hidden = false; });
    form.addEventListener('submit', () => { if (submit) submit.disabled = true; });
  });
}

function prepareModalLayout(dialog, form) {
  if (!dialog || !form) return;
  if (dialog.dataset.modalLayoutPrepared === 'true') return;
  dialog.dataset.modalLayoutPrepared = 'true';
  dialog.classList.add('mp-form-dialog');
  form.classList.add('mp-form-dialog__form');
  const children = [...form.children];
  const header = children.find(element => element.matches('[data-modal-header]') || (
    element.querySelector('h1,h2') && element.querySelector('button[data-modal-close],button[aria-label*="Tutup"],a[aria-label*="Tutup"]')
  ));
  const submit = form.querySelector('button[type="submit"],button:not([type]),input[type="submit"]');
  let footer = children.find(element => element.matches('[data-modal-footer]'));
  if (!footer && submit) {
    let footerCandidate = submit.closest('.flex.justify-end,.flex.justify-between');
    if (footerCandidate) {
      while (footerCandidate.parentElement && footerCandidate.parentElement !== form) footerCandidate = footerCandidate.parentElement;
      footer = footerCandidate;
    }
  }
  if (header) header.classList.add('mp-form-dialog__header');
  if (footer && footer !== header) footer.classList.add('mp-form-dialog__footer');
  let scrollBody = children.find(element => element.matches('.mp-form-dialog__scroll-body'));
  if (!scrollBody) {
    scrollBody = document.createElement('div');
    scrollBody.className = 'mp-form-dialog__scroll-body';
    for (const child of [...form.children]) {
      if (child !== header && child !== footer) scrollBody.append(child);
    }
    form.insertBefore(scrollBody, footer || null);
  }
}

// Parallax berlapis untuk landing page: scroll, gerak pointer, dan reveal.
// Hanya layer dekoratif yang digeser; konten teks tetap diam agar mudah dibaca.
function initializeLandingParallax() {
  const root = document.querySelector('[data-parallax-root]');
  if (!root) return;

  document.documentElement.classList.add('landing-root');

  const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)');
  const finePointer = window.matchMedia('(pointer: fine)');
  const scenes = [...root.querySelectorAll('[data-parallax-scene]')];
  const sceneLayers = scenes.map(scene => ({
    scene,
    layers: [...scene.querySelectorAll('[data-parallax-speed], [data-mouse-speed]')].map(layer => ({
      element: layer,
      speed: Number(layer.dataset.parallaxSpeed) || 0,
      range: Number(layer.dataset.parallaxRange) || 180,
      mouseSpeed: layer.closest('[data-parallax-mouse]') ? (Number(layer.dataset.mouseSpeed) || 0) : 0,
      scale: Number(layer.dataset.parallaxScale) || 0,
      rotate: Number(layer.dataset.parallaxRotate) || 0,
    })),
  }));
  const reveals = [...root.querySelectorAll('[data-reveal]')];
  const nav = root.querySelector('[data-landing-nav]');
  const progress = root.querySelector('[data-landing-progress]');
  const cue = root.querySelector('[data-hero-cue]');
  let pointerX = 0;
  let pointerY = 0;
  let frame = 0;
  let observer = null;
  let active = false;

  const revealAll = () => reveals.forEach(element => element.classList.add('is-visible'));

  const update = () => {
    frame = 0;
    const viewportHeight = window.innerHeight;
    const scrollY = window.scrollY || window.pageYOffset || 0;

    if (nav) nav.classList.toggle('is-scrolled', scrollY > 24);
    if (progress) {
      const scrollable = document.documentElement.scrollHeight - viewportHeight;
      const ratio = scrollable > 0 ? Math.min(1, Math.max(0, scrollY / scrollable)) : 0;
      progress.style.transform = `scaleX(${ratio.toFixed(4)})`;
    }
    if (cue) cue.style.opacity = String(Math.max(0, 1 - scrollY / (viewportHeight * 0.45)));

    for (const { scene, layers } of sceneLayers) {
      const bounds = scene.getBoundingClientRect();
      if (bounds.bottom < -240 || bounds.top > viewportHeight + 240) continue;
      const distance = bounds.top + bounds.height / 2 - viewportHeight / 2;

      for (const layer of layers) {
        const scrollOffset = Math.max(-layer.range, Math.min(layer.range, -distance * layer.speed));
        const mouseX = pointerX * layer.mouseSpeed * 42;
        const mouseY = pointerY * layer.mouseSpeed * 42;
        const scale = 1 + layer.scale * (-distance / viewportHeight);
        const rotate = layer.rotate * (-distance / viewportHeight);
        layer.element.style.transform = `translate3d(${mouseX.toFixed(2)}px, ${(scrollOffset + mouseY).toFixed(2)}px, 0) scale(${scale.toFixed(4)}) rotate(${rotate.toFixed(3)}deg)`;
      }
    }
  };

  const requestUpdate = () => {
    if (!frame) frame = window.requestAnimationFrame(update);
  };

  const onPointerMove = event => {
    pointerX = (event.clientX / window.innerWidth - 0.5) * 2;
    pointerY = (event.clientY / window.innerHeight - 0.5) * 2;
    requestUpdate();
  };

  const onPointerLeave = () => {
    pointerX = 0;
    pointerY = 0;
    requestUpdate();
  };

  const enable = () => {
    if (active) return;
    active = true;
    window.addEventListener('scroll', requestUpdate, { passive: true });
    window.addEventListener('resize', requestUpdate, { passive: true });
    if (finePointer.matches) {
      window.addEventListener('pointermove', onPointerMove, { passive: true });
      document.addEventListener('pointerleave', onPointerLeave);
    }
    update();
  };

  const disable = () => {
    if (!active) return;
    active = false;
    window.removeEventListener('scroll', requestUpdate);
    window.removeEventListener('resize', requestUpdate);
    window.removeEventListener('pointermove', onPointerMove);
    document.removeEventListener('pointerleave', onPointerLeave);
    if (frame) {
      window.cancelAnimationFrame(frame);
      frame = 0;
    }
    root.querySelectorAll('.parallax-layer').forEach(layer => { layer.style.transform = ''; });
    if (progress) progress.style.transform = 'scaleX(0)';
    if (cue) cue.style.opacity = '';
    revealAll();
  };

  if ('IntersectionObserver' in window) {
    root.classList.add('reveal-ready');
    observer = new IntersectionObserver(entries => {
      for (const entry of entries) {
        if (!entry.isIntersecting) continue;
        entry.target.classList.add('is-visible');
        observer.unobserve(entry.target);
      }
    }, { threshold: 0.12, rootMargin: '0px 0px -8% 0px' });
    reveals.forEach(element => observer.observe(element));
  } else {
    revealAll();
  }

  const onMotionPreferenceChange = event => {
    if (event.matches) disable();
    else enable();
  };
  reducedMotion.addEventListener?.('change', onMotionPreferenceChange);

  if (reducedMotion.matches) revealAll();
  else enable();
}

// Initialize on DOM ready
document.addEventListener('DOMContentLoaded', () => {
  initializeLandingParallax();
  initializeModals(document);
  document.querySelectorAll('dialog.mp-form-dialog[data-open-on-load="true"]').forEach(dialog => dialog.showModal());
  const toastHost = document.getElementById('toast-host');
  if (toastHost?.showPopover && !toastHost.matches(':popover-open')) toastHost.showPopover();
  document.querySelectorAll('dialog[open]').forEach(dialog => {
    const firstInvalid = dialog.querySelector('[aria-invalid="true"]');
    const firstControl = dialog.querySelector('input:not([type=hidden]),select,textarea,button');
    (firstInvalid || firstControl)?.focus();
  });
});

// Initialize for HTMX swaps
document.addEventListener('htmx:afterSwap', (evt) => {
  initializeModals(evt.detail.target);
});

// Toast & Confirm handlers
document.addEventListener('click', event => {
  const confirmButton = event.target.closest('form[data-confirm-submit] button[type="submit"],form[data-confirm-submit] button:not([type])');
  if (confirmButton) {
    event.preventDefault();
    const form=confirmButton.closest('form');
    window.MPConfirm?.open({
      title:form.dataset.confirmTitle||'Konfirmasi tindakan',
      message:form.dataset.confirmMessage||'Lanjutkan tindakan ini?',
      confirmLabel:form.dataset.confirmLabel||'Lanjutkan',
      onConfirm:()=>form.requestSubmit(confirmButton)
    });
    return;
  }
  const openButton = event.target.closest('[data-modal-open]');
  if (openButton) { document.getElementById(openButton.dataset.modalOpen)?.showModal(); window.MPToast?.bringToFront(); return }
  const closeButton = event.target.closest('[data-modal-close]');
  if (closeButton) closeButton.closest('dialog')?.close();
});

document.querySelectorAll('#toast-host [role="status"],#toast-host [role="alert"]').forEach(toast => {
  window.setTimeout(() => { toast.classList.add('opacity-0', 'transition-opacity', 'duration-300'); window.setTimeout(() => toast.remove(), 350); }, 7000);
});

window.Angka={
  scales:{rupiah:0,uang:2,qty:4,takaran:6,tarif:4,int:0,selisih:0},
  // Saat pengguna mengetik, titik SELALU pemisah ribuan yang disisipkan
  // wrapper. Buang titik itu sebelum cleave-zen memformat ulang, agar digit
  // baru pada grup terakhir tidak dibaca sebagai desimal lalu terpotong.
  // Contoh: "2.000" + "0" menjadi "2.0000"; tanpa pembersihan ini nilai
  // tampil "2" (hanya digit pertama) alih-alih "20.000".
  sanitizeInput(value,preset='rupiah'){
    let text=String(value??'').replace(/[^0-9,.-]/g,'');
    const negative=preset==='selisih'&&text.startsWith('-');
    text=text.replace(/-/g,'');
    const comma=text.indexOf(',');
    const integer=(comma>=0?text.slice(0,comma):text).replace(/\./g,'').replace(/^0+(?=\d)/,'');
    const fraction=comma>=0?text.slice(comma+1).replace(/\./g,''):'';
    const hasDecimal=preset!=='int'&&comma>=0;
    if(!integer&&!hasDecimal)return negative?'-':'';
    return `${negative?'-':''}${integer||'0'}${hasDecimal?','+fraction:''}`;
  },
  parse(value){
    const text=String(value??'').trim();
    if(!text)return null;
    if(!/^-?[0-9.,]+$/.test(text))return null;
    let canonical=text;
    if(text.includes(',')){
      if(!/^-?(?:(?:[0-9]+|[0-9]{1,3}(?:\.[0-9]{3})+)(?:,[0-9]+)?|,[0-9]+)$/.test(text))return null;
      canonical=text.replace(/\./g,'').replace(',','.');
    }else{
      const unsigned=text.replace(/^-/, '');
      const dotCount=(text.match(/\./g)||[]).length;
      if(dotCount>1){
        if(!/^-?[0-9]{1,3}(?:\.[0-9]{3})+$/.test(text))return null;
        const [integer,...groups]=unsigned.split('.');
        const isThousands=integer!=='0'&&groups.every(group=>group.length===3);
        if(isThousands)canonical=text.replace(/\./g,'');
      }else if(dotCount===1){
        const [integer,fraction]=unsigned.split('.');
        const isThousands=integer!==''&&integer!=='0'&&integer.length<=3&&fraction.length===3;
        if(isThousands)canonical=text.replace(/\./g,'');
      }
    }
    return /^-?(?:\d+(?:\.\d+)?|\.\d+)$/.test(canonical)?canonical:null;
  },
  multiplyRounded(left,right){
    const parseParts=value=>{
      const canonical=this.parse(value);
      if(canonical===null)return null;
      const negative=canonical.startsWith('-');
      const unsigned=negative?canonical.slice(1):canonical;
      const [integer,fraction='']=unsigned.split('.');
      return {negative,coefficient:BigInt((integer||'0')+fraction),scale:fraction.length};
    };
    const a=parseParts(left),b=parseParts(right);
    if(!a||!b)return 0n;
    const product=a.coefficient*b.coefficient;
    const denominator=10n**BigInt(a.scale+b.scale);
    const rounded=(product+denominator/2n)/denominator;
    return a.negative!==b.negative?-rounded:rounded;
  },
  sum(values){return values.reduce((total,value)=>total+BigInt(value||0),0n)},
  roundScaled(value,scale){
    let amount=BigInt(value||0);
    const precision=BigInt(scale);
    if(precision<=0n)return amount;
    const negative=amount<0n;
    if(negative)amount=-amount;
    const divisor=10n**precision;
    amount=(amount+divisor/2n)/divisor;
    return negative?-amount:amount;
  },
  format(value,maxDecimals=null){
    let text=String(value??'').trim();
    if(!/^-?\d+(?:\.\d+)?$/.test(text))return text;
    const negative=text.startsWith('-')&&!/^-0(?:\.0*)?$/.test(text);
    if(text.startsWith('-'))text=text.slice(1);
    let [integer,fraction='']=text.split('.');
    if(maxDecimals!==null){
      fraction=(fraction+'0'.repeat(maxDecimals+1)).slice(0,maxDecimals+1);
      const roundUp=fraction.charAt(maxDecimals)>='5';
      fraction=fraction.slice(0,maxDecimals);
      if(roundUp){
        let digits=(integer+fraction).split('');
        let index=digits.length-1;
        while(index>=0&&digits[index]==='9'){digits[index]='0';index--}
        if(index>=0)digits[index]=String(Number(digits[index])+1);
        else digits.unshift('1');
        const joined=digits.join('');
        const splitAt=joined.length-maxDecimals;
        integer=joined.slice(0,splitAt)||'0';
        fraction=maxDecimals>0?joined.slice(splitAt):'';
      }
    }
    fraction=fraction.replace(/0+$/,'');
    integer=integer.replace(/^0+(?=\d)/,'');
    integer=integer.replace(/\B(?=(\d{3})+(?!\d))/g,'.');
    return `${negative?'-':''}${integer}${fraction?','+fraction:''}`;
  },
  formatInteger(value){return this.format(String(value??'').replace(/\.\d+$/,''),0)},
  formatRupiah(value){
    return new Intl.NumberFormat('id-ID',{style:'currency',currency:'IDR',minimumFractionDigits:0,maximumFractionDigits:0}).format(BigInt(value||0));
  }
};

window.MPToast={
  show({type='info',message='',duration=7000}={}){
    if(!message)return;
    let host=document.getElementById('toast-host');
    if(!host){host=document.createElement('div');host.id='toast-host';host.setAttribute('popover','manual');host.className='mp-toast-host pointer-events-none fixed right-4 top-20 z-[2147483000] flex w-[min(92vw,26rem)] flex-col gap-2';host.setAttribute('aria-live','polite');document.querySelector('[data-authenticated-app]')?.append(host)}
    window.MPToast.bringToFront();
    const error=type==='error',warning=type==='warning';
    const toast=document.createElement('div');
    toast.className=`pointer-events-auto flex items-start justify-between gap-3 rounded-xl border px-4 py-3 text-sm shadow-lg ${error?'border-rose-200 bg-rose-50 text-rose-800 dark:border-rose-900 dark:bg-rose-950 dark:text-rose-200':warning?'border-amber-200 bg-amber-50 text-amber-800 dark:border-amber-900 dark:bg-amber-950 dark:text-amber-200':'border-emerald-200 bg-emerald-50 text-emerald-800 dark:border-emerald-900 dark:bg-emerald-950 dark:text-emerald-200'}`;
    toast.setAttribute('role',error?'alert':'status');
    const text=document.createElement('span');text.textContent=message;
    const close=document.createElement('button');close.type='button';close.className='shrink-0 font-bold opacity-70 hover:opacity-100';close.setAttribute('aria-label','Tutup notifikasi');close.textContent='×';close.addEventListener('click',()=>toast.remove());
    toast.append(text,close);host.append(toast);
    window.setTimeout(()=>{toast.classList.add('opacity-0','transition-opacity','duration-300');window.setTimeout(()=>toast.remove(),350)},duration);
  },
  bringToFront(){
    const host=document.getElementById('toast-host');
    if(!host?.showPopover)return;
    if(host.matches(':popover-open'))host.hidePopover();
    host.showPopover();
  }
};

window.MPConfirm={
  open({title='Konfirmasi',message='Lanjutkan tindakan ini?',confirmLabel='Lanjutkan',onConfirm}){
    const host=document.getElementById('mp-confirm-host');
    if(!host)return false;
    const dialog=document.createElement('dialog');
    dialog.className='mp-confirm-dialog';
    dialog.innerHTML='<h2 class="text-lg font-bold"></h2><p class="mt-2 text-sm text-fg-muted"></p><div class="mt-5 flex flex-wrap justify-end gap-2"><button type="button" class="btn-secondary" data-cancel>Batal</button><button type="button" class="btn-primary" data-confirm></button></div>';
    dialog.querySelector('h2').textContent=title;
    dialog.querySelector('p').textContent=message;
    dialog.querySelector('[data-confirm]').textContent=confirmLabel;
    host.replaceChildren(dialog);
    dialog.querySelector('[data-cancel]').addEventListener('click',()=>dialog.close());
    dialog.querySelector('[data-confirm]').addEventListener('click',()=>{dialog.close();onConfirm?.()});
    dialog.addEventListener('close',()=>dialog.remove(),{once:true});
    dialog.showModal();
    window.MPToast?.bringToFront();
    return true;
  }
};

(()=>{
  let formatNumeral=null;
  // Vendor lokal berversi tersemat menggantikan CDN; URL diturunkan dari src
  // app.js agar mengikuti STATIC_URL. Bila gagal, formatter lokal dipakai.
  const scriptSrc=(document.currentScript||{}).src||'';
  const cleaveUrl=scriptSrc?new URL('./vendor/cleave-zen-0.0.17.module.js',scriptSrc).href:'';
  ;(cleaveUrl?import(cleaveUrl):Promise.reject('vendor cleave-zen tidak ditemukan'))
    .then(module=>{formatNumeral=module.formatNumeral})
    .catch(error=>console.warn('Cleave-Zen vendor tidak dapat dimuat; memakai formatter angka lokal.',error));
  const scales=window.Angka.scales;
  // Nilai awal dari server sudah berformat Indonesia. Nilai desimal bertitik
  // (mis. "1.5000" dari data JSON/Python) hanya diubah sekali saat inisialisasi;
  // nilai yang sudah bertitik ribuan seperti "1.500" dibiarkan.
  const fromCanonical=value=>{
    const text=String(value??'').trim();
    const dots=(text.match(/\./g)||[]).length;
    if(text.includes(',')||dots!==1||!/^-?\.?\d+\.\d+$/.test(text))return text;
    const dot=text.lastIndexOf('.');
    const integer=text.slice(0,dot).replace(/^-/, '');
    const fraction=text.slice(dot+1);
    const isThousands=integer!==''&&integer!=='0'&&integer.length<=3&&fraction.length===3;
    return isThousands?text:text.slice(0,dot)+','+fraction;
  };
  const formatLocal=(value,preset)=>{
    let text=String(value??'').replace(/[^0-9,.-]/g,'');
    const negative=text.startsWith('-');
    text=text.replace(/-/g,'');
    const comma=text.indexOf(',');
    const hasDecimal=preset!=='int'&&comma>=0;
    let integer=(hasDecimal?text.slice(0,comma):text).replace(/[.,]/g,'');
    const fraction=hasDecimal?text.slice(comma+1).replace(/[.,]/g,'').slice(0,scales[preset]??4):'';
    integer=integer.replace(/^0+(?=\d)/,'').replace(/\B(?=(\d{3})+(?!\d))/g,'.');
    return `${negative?'-':''}${integer}${hasDecimal?','+fraction:''}`;
  };
  const formatValue=(value,preset,options)=>formatNumeral?formatNumeral(value,options):formatLocal(value,preset);
  const trimDecimalZeros=value=>{
    const text=String(value??'');
    const comma=text.indexOf(',');
    if(comma<0)return text;
    const fraction=text.slice(comma+1).replace(/0+$/,'');
    return fraction?`${text.slice(0,comma)},${fraction}`:text.slice(0,comma);
  };
  const caretFromEnd=(text,digits)=>{
    let index=text.length;
    while(digits>0&&index>0){
      index--;
      if(/[0-9]/.test(text[index]))digits--;
    }
    return index;
  };
  const initialize=input=>{
    if(input.dataset.angkaReady==='true')return;
    input.dataset.angkaReady='true';
    const preset=input.dataset.angka||'rupiah';
    const options={numeral:true,numeralThousandsGroupStyle:'thousand',numeralDecimalMark:',',delimiter:'.',numeralDecimalScale:scales[preset]??4,numeralPositiveOnly:!['selisih'].includes(preset)};
    input.addEventListener('input',()=>{
      const raw=input.value;
      const tail=Math.max(0,raw.length-(input.selectionEnd??raw.length));
      const endsWithDecimal=preset!=='int'&&/[.,]$/.test(raw);
      let formatted=formatValue(window.Angka.sanitizeInput(raw,preset),preset,options);
      if(endsWithDecimal&&!/[,.]$/.test(formatted))formatted+=',';
      input.value=formatted;
      if(document.activeElement===input){
        const position=tail>0?caretFromEnd(formatted,tail):formatted.length;
        input.setSelectionRange(position,position);
      }
      input.dispatchEvent(new CustomEvent('angka:input',{bubbles:true}));
    });
    input.addEventListener('blur',()=>{input.value=trimDecimalZeros(input.value)});
    if(input.value)input.value=trimDecimalZeros(formatValue(window.Angka.sanitizeInput(fromCanonical(input.value),preset),preset,options));
  };
  const scan=root=>{
    if(root.matches?.('[data-angka]'))initialize(root);
    root.querySelectorAll?.('[data-angka]').forEach(initialize);
  };
  scan(document);
  new MutationObserver(records=>records.forEach(record=>record.addedNodes.forEach(node=>{if(node.nodeType===1)scan(node)}))).observe(document.documentElement,{childList:true,subtree:true});
})();

document.addEventListener('click',event=>{
  const addButton=event.target.closest('[data-add-variety]');
  if(!addButton)return;
  const total=document.querySelector('#id_varieties-TOTAL_FORMS');
  const target=document.getElementById('production-setup-variety-rows');
  const template=document.getElementById('production-setup-variety-template');
  if(!total||!target||!template)return;
  const index=Number(total.value);
  if(index>=100){window.MPToast?.show({type:'warning',message:'Maksimal 100 jenis jamur per tenant.'});return}
  const fragment=template.content.cloneNode(true);
  const row=fragment.querySelector('article');
  row.querySelectorAll('[name],[id],[for]').forEach(element=>{
    for(const attribute of ['name','id','for']){
      const current=element.getAttribute(attribute);
      if(current)element.setAttribute(attribute,current.replaceAll('__prefix__',String(index)));
    }
  });
  row.querySelectorAll('input').forEach(input=>{if(input.type==='checkbox')input.checked=false;else input.value=''});
  total.value=String(index+1);
  target.append(fragment);
});

document.addEventListener('input',event=>{
  const nameField=event.target.closest('[data-variety-name]');
  if(!nameField)return;
  const row=nameField.closest('article');
  const codeField=row?.querySelector('[data-variety-code]');
  if(!codeField||codeField.dataset.manual==='true')return;
  const generated=nameField.value.trim().toLowerCase()
    .normalize('NFKD').replace(/[\\u0300-\\u036f]/g,'')
    .replace(/[^a-z0-9]+/g,'-').replace(/^-|-$/g,'').slice(0,40);
  codeField.value=generated;
  codeField.dataset.autoGenerated='true';
});
document.addEventListener('input',event=>{
  const codeField=event.target.closest('[data-variety-code]');
  if(!codeField)return;
  delete codeField.dataset.autoGenerated;
  codeField.dataset.manual='true';
});

document.addEventListener('keydown',event=>{
  if((event.metaKey||event.ctrlKey)&&event.key.toLowerCase()==='k'){
    event.preventDefault();
    document.querySelector('header input[name="q"]')?.focus();
  }
});

document.addEventListener('alpine:init',()=>{
  Alpine.data('baglogRoomForm',()=>({
    rows:null,
    startNumber:1,
    init(){
      this.rows=this.$root.querySelector('#baglog-rack-rows');
      this.startNumber=Number(this.rows?.dataset.rackStartNumber||1);
      this.refreshCodes();
    },
    prefix(){
      const kind=this.$root.querySelector('[data-rack-kind]')?.value;
      const location=this.$root.querySelector('[data-rack-location-name]')?.value||'';
      const letters=location.trim().normalize('NFKD').replace(/[\u0300-\u036f]/g,'').toUpperCase().replace(/[^A-Z0-9]/g,'');
      const kindPrefix=kind==='kumbung'?'KU':'IN';
      return `${kindPrefix}-${(letters.slice(0,2)||'XX').padEnd(2,'X')}`;
    },
    activeRows(){return [...(this.rows?.querySelectorAll('[data-rack-row]')||[])].filter(row=>!row.hidden)},
    refreshCodes(){
      if(!this.rows)return;
      const prefix=this.prefix();
      this.activeRows().forEach((row,index)=>{
        const output=row.querySelector('[data-rack-code-preview]');
        if(output)output.textContent=`${prefix}${String(this.startNumber+index).padStart(3,'0')}`;
      });
      this.rows.dataset.rackPrefixDefault=prefix;
    },
    addRow(){
      const total=this.$root.querySelector('[name="racks-TOTAL_FORMS"]');
      const template=this.$root.querySelector('#baglog-rack-row-template');
      if(!total||!template)return;
      const index=Number(total.value);
      if(index>=30){window.MPToast?.show({type:'warning',message:'Maksimal 30 rak dapat ditambahkan sekaligus.'});return}
      const fragment=template.content.cloneNode(true);
      fragment.querySelectorAll('[name],[id],[for]').forEach(element=>{
        for(const attribute of ['name','id','for']){
          const current=element.getAttribute(attribute);
          if(current)element.setAttribute(attribute,current.replaceAll('__prefix__',String(index)));
        }
      });
      total.value=String(index+1);
      this.rows.append(fragment);
      this.refreshCodes();
    },
    removeRow(button){
      const row=button.closest('[data-rack-row]');
      const deleteField=row?.querySelector('input[name$="-DELETE"]');
      if(deleteField){deleteField.value='on';row.hidden=true;this.refreshCodes()}
    }
  }));
  Alpine.data('tabset',()=>({active:'materials'}));
  Alpine.data('materialPicker',()=>({
    materials:[],
    rows:[],
    recipes:[],
    nextKey:1,
    recipeApplied:false,
    recipeBaseLines:[],
    init(materials,initialRows=[],recipes=[]){
      this.materials=Array.isArray(materials)?materials:[];
      this.seedMaterials=this.$root.closest('#inoculation-modal')?JSON.parse(document.getElementById('inoculation-seed-materials')?.textContent||'[]'):[];
      this.recipes=Array.isArray(recipes)?recipes:[];
      this.batchMode=Boolean(this.$root.closest('#mixing-batch-modal'));
      this.loggingMode=Boolean(this.$root.closest('#logging-batch-modal'));
      this.sterilizationMode=Boolean(this.$root.closest('#sterilization-run-modal'));
      const rows=Array.isArray(initialRows)?initialRows:[];
      if(rows.length){
        this.rows=rows.map(item=>({key:this.nextKey++,materialId:String(item.materialId||''),quantity:item.quantity||'',materialError:item.materialError||'',quantityError:item.quantityError||''}));
      }else if(this.materials.length)this.addRow();
      if(this.batchMode){
        const selectedVersion=this.$root.closest('#mixing-batch-modal')?.querySelector('[name="recipe_version_id"]')?.value;
        const recipe=this.recipes.find(item=>String(item.id)===String(selectedVersion));
        this.recipeApplied=Boolean(recipe);
        if(recipe)this.recipeBaseLines=recipe.lines.map(line=>({materialId:String(line.material_id),quantity:String(line.quantity)}));
        this.$nextTick(()=>this.totalCost());
      }else if(this.loggingMode){
        this.$nextTick(()=>{this.syncLoggingBaglogCount();this.totalCost()});
      }else if(this.sterilizationMode){
        this.$nextTick(()=>this.totalCost());
      }
      this.inoculationMode=Boolean(this.$root.closest('#inoculation-modal'));
      if(this.inoculationMode){
        this.$root.addEventListener('input',event=>{
          if(event.target.matches('[data-inoculation-quantity],[data-inoculation-source-quantity]'))queueMicrotask(()=>this.updateInoculationPresetScale());
        });
        this.$root.addEventListener('change',event=>{
          if(event.target.matches('[data-inoculation-quantity],[data-inoculation-source],[data-inoculation-source-quantity]'))this.updateInoculationPresetScale();
        });
        this.$nextTick(()=>{this.updateInoculationPresetScale();this.totalCost()});
      }
    },
    selectedIds(){return this.rows.map(row=>row.materialId).filter(Boolean)},
    hasUnselectedMaterial(){return this.materials.some(item=>!this.selectedIds().includes(String(item.id)))},
    optionsFor(row){
      const selected=this.selectedIds();
      return this.materials.filter(item=>!selected.includes(String(item.id))||String(item.id)===String(row.materialId));
    },
    unitFor(row){return this.materials.find(item=>String(item.id)===String(row.materialId))?.unit_code||''},
    autoBaglogMaterial(row){
      return this.materials.find(item=>String(item.id)===String(row.materialId)&&item.follows_baglog_count);
    },
    loggingQuantityLocked(row){return this.loggingMode&&Boolean(this.autoBaglogMaterial(row))},
    syncLoggingBaglogCount(){
      if(!this.loggingMode)return;
      const root=this.$root.closest('#logging-batch-modal');
      const raw=root?.querySelector('[name="baglog_count"]')?.value||'';
      const parsed=window.Angka.parse(raw);
      const count=parsed!==null&&/^\d+$/.test(parsed)?BigInt(parsed):null;
      this.rows.forEach((row,index)=>{
        const material=this.autoBaglogMaterial(row);
        if(!material)return;
        let quantity='';
        if(count!==null){
          const factor=this.toScaledInteger(material.quantity_per_baglog||'1',4);
          if(factor>0n){
            const scaled=count*factor;
            const whole=scaled/10000n;
            const fraction=(scaled%10000n).toString().padStart(4,'0').replace(/0+$/,'');
            quantity=fraction?`${whole}.${fraction}`:whole.toString();
          }
        }
        const display=this.displayQuantity(quantity);
        row.quantity=display;
        const input=root?.querySelector(`[name="material_qty_${index+1}"]`);
        if(input)input.value=display;
      });
    },
    rowCost(row){
      const material=this.materials.find(item=>String(item.id)===String(row.materialId));
      return material?window.Angka.multiplyRounded(row.quantity,material.unit_cost):0n;
    },
    materialCost(){return window.Angka.sum(this.rows.map(row=>this.rowCost(row)))},
    totalCost(){
      const total=window.Angka.sum(this.rows.map(row=>this.rowCost(row)));
      if(this.batchMode)this.updateBatchCostPreview(total);
      if(this.loggingMode)this.updateLoggingCostPreview(total);
      if(this.sterilizationMode)this.updateSterilizationCostPreview(total);
      if(this.$root.closest('#inoculation-modal')){
        const root=this.$root.closest('#inoculation-modal');
        root.querySelector('[data-inoculation-shared-material-cost]')?.replaceChildren(this.formatRupiah(total));
        this.updateInoculationPreview();
      }
      return total;
    },
    formatRupiah(value){return window.Angka.formatRupiah(value)},
    displayQuantity(value){return window.Angka.format(String(value??''),4)},
    updateCostSummary(root,{previous=0n,materials=0n,support=0n,machine=0n,total=null,quantity=0n,quantityLabel='baglog',goodLabel='baglog'}={}){
      if(!root)return;
      const totalCost=total??(previous+materials+support+(machine??0n));
      const display=value=>this.formatRupiah(window.Angka.roundScaled(value,4));
      root.querySelector('[data-cost-summary-value="previous"]')?.replaceChildren(display(previous));
      root.querySelector('[data-cost-summary-value="materials"]')?.replaceChildren(display(materials));
      root.querySelector('[data-cost-summary-value="support"]')?.replaceChildren(display(support));
      if(machine!==null)root.querySelector('[data-cost-summary-value="machine"]')?.replaceChildren(display(machine));
      root.querySelector('[data-cost-summary-value="total"]')?.replaceChildren(display(totalCost));
      const hpp=quantity>0n?(totalCost+quantity/2n)/quantity:null;
      root.querySelector('[data-cost-summary-value="hpp"]')?.replaceChildren(hpp===null?'—':`${display(hpp)} / ${goodLabel}`);
      root.querySelector('[data-cost-summary-value="formula"]')?.replaceChildren(hpp===null?'Lengkapi data proses untuk menghitung HPP.':`${display(totalCost)} total ÷ ${quantity.toString()} ${quantityLabel}`);
    },
    selectedMachineRate(root){
      const inputs=[...root.querySelectorAll('[name="machine_ids"]')];
      if(inputs.length)return inputs.filter(input=>input.checked).reduce((sum,input)=>sum+this.toScaledInteger(input.dataset.machineCostPerBaglog||'0',4),0n);
      return this.toScaledInteger(root.querySelector('[data-machine-cost-per-baglog]')?.dataset.machineCostPerBaglog||'0',4);
    },
    updateBatchCostPreview(materialCost){
      const recipe=this.selectedRecipe();
      const baglogCount=this.estimatedBaglogCount(recipe);
      const root=this.$root.closest('#mixing-batch-modal');
      const machineRate=this.selectedMachineRate(root);
      const machineCost=baglogCount>0n?(machineRate*baglogCount+5000n)/10000n:0n;
      this.updateCostSummary(root,{materials:materialCost*10000n,machine:machineCost*10000n,quantity:baglogCount,quantityLabel:'baglog estimasi'});
    },
    selectedRecipe(){return this.recipes.find(item=>String(item.id)===String(this.$root.closest('#mixing-batch-modal')?.querySelector('[name="recipe_version_id"]')?.value))},
    applyInoculationPreset(versionId){
      const preset=this.recipes.find(item=>String(item.id)===String(versionId));
      this.inoculationPreset=preset||null;
      this.rows=preset?preset.lines.map(line=>({key:this.nextKey++,materialId:String(line.material_id),quantity:this.displayQuantity(line.quantity),materialError:'',quantityError:''})):(this.materials.length?[{key:this.nextKey++,materialId:'',quantity:'',materialError:'',quantityError:''}]:[]);
      this.$nextTick(()=>{
        if(preset)this.updateInoculationPresetScale();
        this.totalCost();
      });
    },
    updateInoculationPreview(){
      const root=this.$root.closest('#inoculation-modal');
      if(!root)return;
      const selectedSources=[...root.querySelectorAll('[data-inoculation-source]:checked')].map(input=>{
        const quantity=this.toScaledInteger(root.querySelector(`[data-inoculation-source-quantity="${input.value}"]`)?.value||'0',0);
        const unitCost=this.toScaledInteger(input.dataset.cost||'0',8);
        return {quantity,unitCost};
      }).filter(item=>item.quantity>0n);
      const sourceQuantity=selectedSources.reduce((sum,item)=>sum+item.quantity,0n);
      const sourceTotalCost=selectedSources.reduce((sum,item)=>sum+item.unitCost*item.quantity,0n);
      const sourceUnitCost=sourceQuantity>0n?(sourceTotalCost+sourceQuantity/2n)/sourceQuantity:0n;
      root.querySelector('[data-inoculation-source-cost]')?.replaceChildren(sourceQuantity>0n?`${this.formatRupiah(window.Angka.roundScaled(sourceUnitCost,8))} / baglog`:'—');
      const allocations=[];
      // Biaya pendukung tetap pada skala 4 desimal untuk konsisten dengan
      // biaya bibit dan biaya lot sumber; pembulatan hanya saat ditampilkan.
      const sharedMaterialCostScaled=this.rows.reduce((sum,row)=>{
        const material=this.materials.find(item=>String(item.id)===String(row.materialId));
        if(!material)return sum;
        const quantity=this.toScaledInteger(row.quantity||'0',4);
        const unitCost=this.toScaledInteger(material.unit_cost||'0',8);
        return sum+(quantity*unitCost+50000000n)/100000000n;
      },0n);
      let totalCost=0n;
      let totalSeedCost=0n;
      let totalSourceCost=0n;
      const countInputs=[...root.querySelectorAll('[data-inoculation-field="count"]')];
      const sourceCounts=countInputs.map(input=>this.toScaledInteger(input.value||'0',0));
      const totalInputCount=sourceCounts.reduce((sum,count)=>sum+count,0n);
      const machineCosts=JSON.parse(root.querySelector('#inoculation-machine-costs')?.textContent||'{}');
      const selectedMachine=root.querySelector('[name="machine"]')?.value||'';
      const machineCostPerBaglog=this.toScaledInteger(machineCosts[selectedMachine]||'0',4);
      const totalMachineCost=machineCostPerBaglog*totalInputCount;
      let lastSourceIndex=-1;
      sourceCounts.forEach((count,index)=>{if(count>0n)lastSourceIndex=index;});
      const sourceTotalCostScaled4=(sourceTotalCost+5000n)/10000n;
      let sourceCostAssigned=0n;
      let machineCostAssigned=0n;
      for(const [inputIndex,input] of countInputs.entries()){
        const varietyId=input.dataset.varietyId;
        const count=this.toScaledInteger(input.value||'0',0);
        const reject=this.toScaledInteger(root.querySelector(`[data-inoculation-field="reject"][data-variety-id="${varietyId}"]`)?.value||'0',0);
        const good=count>reject?count-reject:0n;
        const seedSelect=root.querySelector(`[data-inoculation-field="seed"][data-variety-id="${varietyId}"]`);
        const seedQuantity=this.toScaledInteger(root.querySelector(`[data-inoculation-field="seed-quantity"][data-variety-id="${varietyId}"]`)?.value||'0',4);
        const seed=this.seedMaterials.find(item=>String(item.id)===String(seedSelect?.value));
        const seedUnitCost=this.toScaledInteger(seed?.unit_cost||'0',8);
        const seedCost=seed?(seedQuantity*seedUnitCost+50000000n)/100000000n:0n;
        const sourceCost=count>0n&&totalInputCount>0n
          ?(inputIndex===lastSourceIndex?sourceTotalCostScaled4-sourceCostAssigned:(sourceTotalCostScaled4*count+totalInputCount/2n)/totalInputCount)
          :0n;
        sourceCostAssigned+=sourceCost;
        const machineCost=count>0n&&totalInputCount>0n
          ?(inputIndex===lastSourceIndex?totalMachineCost-machineCostAssigned:(totalMachineCost*count+totalInputCount/2n)/totalInputCount)
          :0n;
        machineCostAssigned+=machineCost;
        if(count>0n)allocations.push({varietyId,count,reject,good,seedCost,sourceCost,machineCost});
      }
      const totalGood=allocations.reduce((sum,item)=>sum+item.good,0n);
      let sharedAssigned=0n;
      allocations.forEach((item,index)=>{
        let shared=0n;
        if(totalGood>0n){
          shared=index===allocations.length-1?sharedMaterialCostScaled-sharedAssigned:(sharedMaterialCostScaled*item.good+totalGood/2n)/totalGood;
          sharedAssigned+=shared;
        }
        const allocationCost=item.sourceCost+item.seedCost+shared+item.machineCost;
        totalCost+=allocationCost;
        totalSeedCost+=item.seedCost;
        totalSourceCost+=item.sourceCost;
        root.querySelector(`[data-inoculation-seed-cost="${item.varietyId}"]`)?.replaceChildren(this.formatRupiah(window.Angka.roundScaled(item.seedCost,4)));
        const label=root.querySelector(`[data-inoculation-variety-cost="${item.varietyId}"]`);
        if(label){
          const perGood=item.good>0n?(allocationCost+item.good/2n)/item.good:0n;
          label.textContent=item.count>0n?`${this.formatRupiah(window.Angka.roundScaled(perGood,4))} / baglog baik`:'—';
        }
      });
      root.querySelector('[data-inoculation-shared-material-cost]')?.replaceChildren(this.formatRupiah(window.Angka.roundScaled(sharedMaterialCostScaled,4)));
      root.querySelector('[data-inoculation-machine-cost]')?.replaceChildren(this.formatRupiah(window.Angka.roundScaled(totalMachineCost,4)));
      const totalCostRounded=window.Angka.roundScaled(totalCost,4);
      root.querySelector('[data-inoculation-source-total-cost]')?.replaceChildren(this.formatRupiah(window.Angka.roundScaled(totalSourceCost,4)));
      root.querySelector('[data-inoculation-seed-total-cost]')?.replaceChildren(this.formatRupiah(window.Angka.roundScaled(totalSeedCost,4)));
      root.querySelector('[data-inoculation-total-cost]')?.replaceChildren(this.formatRupiah(totalCostRounded));
      root.querySelector('[data-inoculation-cost-per-baglog]')?.replaceChildren(totalGood>0n?`${this.formatRupiah(window.Angka.roundScaled((totalCost+totalGood/2n)/totalGood,4))} / baglog baik`:'—');
      root.querySelector('[data-inoculation-cost-formula]')?.replaceChildren(totalGood>0n?`${this.formatRupiah(totalCostRounded)} total ÷ ${totalGood.toString()} baglog baik`:'Isi alokasi baglog dan bibit untuk menghitung HPP.');
      this.updateCostSummary(root,{previous:totalSourceCost,materials:totalSeedCost,support:sharedMaterialCostScaled,machine:totalMachineCost,total:totalCost,quantity:totalGood,quantityLabel:'baglog baik',goodLabel:'baglog baik'});
    },
    updateInoculationPresetScale(){
      const root=this.$root.closest('#inoculation-modal');
      if(!root)return;
      let targetCount=0n;
      for(const input of root.querySelectorAll('[data-inoculation-quantity]')){
        const value=window.Angka.parse(input.value);
        if(value!==null&&/^\d+$/.test(value))targetCount+=BigInt(value);
      }
      const selectedSources=[...root.querySelectorAll('[data-inoculation-source]:checked')];
      let available=0n;
      for(const checkbox of root.querySelectorAll('[data-inoculation-source]')){
        const quantity=root.querySelector(`[data-inoculation-source-quantity="${checkbox.value}"]`);
        if(quantity)quantity.disabled=!checkbox.checked;
        if(checkbox.checked)available+=BigInt(checkbox.dataset.available||'0');
      }
      const taken=selectedSources.reduce((sum,checkbox)=>sum+this.toScaledInteger(root.querySelector(`[data-inoculation-source-quantity="${checkbox.value}"]`)?.value||'0',0),0n);
      const label=root.querySelector('[data-inoculation-total]');
      if(label)label.textContent=`${window.Angka.formatInteger(targetCount)} / ${window.Angka.formatInteger(taken)} baglog diambil · sisa pilihan ${window.Angka.formatInteger(available)}`;
      if(label)label.classList.toggle('text-rose-600',targetCount!==taken);
      const preset=this.inoculationPreset;
      if(!preset)return;
      const standard=BigInt(preset.standard_baglog_count);
      for(let index=0;index<this.rows.length;index++){
        const row=this.rows[index];
        const base=preset.lines.find(line=>String(line.material_id)===String(row.materialId));
        if(!base)continue;
        const baseScaled=this.toScaledInteger(base.quantity,4);
        // Tampilkan takaran basis saat belum ada alokasi; setelah ada alokasi,
        // skalakan terhadap total baglog semua jenis jamur.
        const scaled=targetCount===0n?baseScaled:(baseScaled*targetCount+standard/2n)/standard;
        const whole=scaled/10000n;
        const fraction=(scaled%10000n).toString().padStart(4,'0').replace(/0+$/,'');
        row.quantity=this.displayQuantity(fraction?`${whole}.${fraction}`:whole.toString());
        const input=root.querySelector(`[name="material_qty_${index+1}"]`);
        if(input&&input.value!==row.quantity){
          input.dataset.inoculationPresetScaling='true';
          input.value=row.quantity;
          input.dispatchEvent(new Event('input',{bubbles:true}));
          delete input.dataset.inoculationPresetScaling;
        }
      }
    },
    updateLoggingCostPreview(){
      const root=this.$root.closest('#logging-batch-modal');
      if(!root)return;
      const materialCost=this.materialCost();
      const count=this.toScaledInteger(root.querySelector('[name="baglog_count"]')?.value||'0',0);
      const machineRate=this.selectedMachineRate(root);
      const machineCost=count>0n?(machineRate*count+5000n)/10000n:0n;
      const batchId=root.querySelector('[name="mixing_batch_id"]')?.value||'';
      let sourceCosts={};
      try{sourceCosts=JSON.parse(document.getElementById('logging-source-costs')?.textContent||'{}')}catch{}
      const sourceCostPerBaglog=this.toScaledInteger(sourceCosts[batchId]||'0',4);
      const sourceCost=sourceCostPerBaglog*count;
      this.updateCostSummary(root,{previous:sourceCost,materials:materialCost*10000n,machine:machineCost*10000n,quantity:count,quantityLabel:'baglog aktual'});
    },
    updateSterilizationCostPreview(materialCost){
      const root=this.$root.closest('#sterilization-run-modal');
      if(!root)return;
      const machineField=root.querySelector('[name="machine"]');
      const machineId=machineField?.value||'';
      let capacities={};
      try{capacities=JSON.parse(machineField?.dataset.machineCapacities||'{}')}catch{}
      const capacity=Number(capacities[machineId]||0);
      let loaded=0n;
      let inputCost=0n;
      let selectedCount=0;
      let warning='';
      for(const row of root.querySelectorAll('[data-sterilization-source-row]')){
        const selected=row.querySelector('[data-sterilization-source-selected]')?.checked;
        const quantityField=row.querySelector('[data-sterilization-source-quantity]');
        if(quantityField)quantityField.disabled=!selected;
        if(!selected)continue;
        selectedCount++;
        const parsed=window.Angka.parse(quantityField?.value||'');
        const quantity=parsed!==null&&/^\d+$/.test(parsed)?BigInt(parsed):0n;
        const available=BigInt(row.dataset.sourceAvailable||'0');
        if(quantity<=0n)warning='Isi jumlah positif untuk setiap lot yang dipilih.';
        else if(quantity>available)warning='Jumlah per lot tidak boleh melebihi saldo yang tersedia.';
        loaded+=quantity;
        inputCost+=this.toScaledInteger(row.dataset.sourceCost||'0',4)*quantity;
      }
      if(!selectedCount)warning='Pilih minimal satu lot Logging.';
      else if(loaded>BigInt(capacity))warning=`Total ${window.Angka.formatInteger(loaded)} melebihi kapasitas Steamer ${window.Angka.formatInteger(capacity)} baglog.`;
      const totalLabel=root.querySelector('[data-sterilization-source-total]');
      if(totalLabel)totalLabel.textContent=`${window.Angka.formatInteger(loaded)} / ${window.Angka.formatInteger(capacity)} baglog · ${selectedCount} lot dipilih`;
      const warningLabel=root.querySelector('[data-sterilization-source-warning]');
      if(warningLabel){warningLabel.textContent=warning;warningLabel.hidden=!warning}
      const rejected=this.toScaledInteger(root.querySelector('[name="reject_count"]')?.value||'0',0);
      const good=loaded>rejected?loaded-rejected:0n;
      const total=inputCost+materialCost*10000n;
      this.updateCostSummary(root,{previous:inputCost,materials:materialCost*10000n,machine:null,total,quantity:good,quantityLabel:'baglog baik',goodLabel:'baglog baik'});
    },
    toScaledInteger(value,scale){
      const canonical=window.Angka.parse(value);
      if(canonical===null)return 0n;
      const negative=canonical.startsWith('-');
      const unsigned=negative?canonical.slice(1):canonical;
      const [integer,fraction='']=unsigned.split('.');
      const valueScaled=BigInt((integer||'0')+(fraction+'0'.repeat(scale)).slice(0,scale));
      return negative?-valueScaled:valueScaled;
    },
    estimatedBaglogCount(recipe=this.selectedRecipe()){
      if(!recipe){
        const input=this.$root.closest('#mixing-batch-modal')?.querySelector('[name="estimated_baglog_count"]');
        return this.toScaledInteger(input?.value||'0',0);
      }
      const reference=recipe.lines.find(line=>String(line.material_id)===String(recipe.reference_material_id));
      const selected=this.rows.find(row=>String(row.materialId)===String(recipe.reference_material_id));
      if(!reference||!selected)return 0n;
      const quantity=this.toScaledInteger(selected.quantity,4);
      const base=this.toScaledInteger(reference.quantity,4);
      if(quantity<=0n||base<=0n)return 0n;
      const estimate=(BigInt(recipe.standard_baglog_count)*quantity+base/2n)/base;
      return estimate>0n?estimate:1n;
    },
    quantityLocked(row){
      if(!this.batchMode||!this.recipeApplied)return false;
      const recipe=this.selectedRecipe();
      if(!recipe)return false;
      return String(row.materialId)!==String(recipe.reference_material_id);
    },
    recalculate(row,value){
      if(!row)return;
      row.quantity=value;
      if(this.batchMode&&this.recipeApplied){
        const recipe=this.selectedRecipe();
        if(row.materialId===String(recipe?.reference_material_id))this.scaleRecipeFromReference(row.quantity);
      }
      if(this.batchMode||this.loggingMode||this.sterilizationMode||this.inoculationMode)this.totalCost();
    },
    scaleRecipeFromReference(value){
      const recipe=this.selectedRecipe();
      const referenceMaterialId=String(recipe?.reference_material_id);
      const referenceLine=this.recipeBaseLines.find(line=>line.materialId===referenceMaterialId);
      const referenceValue=this.toScaledInteger(value,4);
      const referenceBase=this.toScaledInteger(referenceLine?.quantity,4);
      if(!referenceLine||referenceBase<=0n||referenceValue<0n)return;
      this.rows.forEach((row,index)=>{
        if(row.materialId===referenceMaterialId){
          row.quantity=value;
          return;
        }
        const base=this.recipeBaseLines.find(line=>line.materialId===row.materialId);
        if(!base)return;
        const baseScaled=this.toScaledInteger(base.quantity,4);
        const scaled=(baseScaled*referenceValue+referenceBase/2n)/referenceBase;
        const whole=scaled/10000n;
        const fraction=(scaled%10000n).toString().padStart(4,'0').replace(/0+$/,'');
        row.quantity=this.displayQuantity(fraction?`${whole}.${fraction}`:whole.toString());
        const input=this.$root.querySelector(`[name="material_qty_${index+1}"]`);
        if(input)input.value=row.quantity;
      });
    },
    applyRecipe(versionId){
      const recipe=this.recipes.find(item=>String(item.id)===String(versionId));
      if(!recipe){
        this.recipeApplied=false;
        this.recipeBaseLines=[];
        this.rows=this.materials.length?[{key:this.nextKey++,materialId:'',quantity:'',materialError:'',quantityError:''}]:[];
        this.totalCost();
        return;
      }
      this.recipeApplied=true;
      this.recipeBaseLines=recipe.lines.map(line=>({materialId:String(line.material_id),quantity:String(line.quantity)}));
      this.rows=this.recipeBaseLines.map(line=>({key:this.nextKey++,materialId:line.materialId,quantity:this.displayQuantity(line.quantity),materialError:'',quantityError:''}));
      this.totalCost();
    },
    addRow(){
      if(!this.hasUnselectedMaterial())return;
      this.rows.push({key:this.nextKey++,materialId:'',quantity:''});
      if(this.loggingMode||this.sterilizationMode||this.inoculationMode)this.totalCost();
    },
    removeRow(index){this.rows.splice(index,1);if(this.loggingMode||this.sterilizationMode||this.inoculationMode)this.totalCost()},
    updateSelection(row){
      if(row.materialId){
        const duplicates=this.rows.filter(item=>item!==row&&String(item.materialId)===String(row.materialId));
        if(duplicates.length)row.materialId='';
      }
      if(this.loggingMode){
        this.syncLoggingBaglogCount();
        this.totalCost();
      }else if(this.sterilizationMode)this.totalCost();
    }
  }));
});
