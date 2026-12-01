// Server-rendered validation errors need a predictable keyboard destination.
// This changes only focus: form values and server validation remain authoritative.
const pageError = document.querySelector('main .error[role="alert"]');
if (pageError) {
  pageError.setAttribute("tabindex", "-1");
  pageError.focus();
}
