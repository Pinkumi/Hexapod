/* La navegación solo cambia qué controles se muestran. */
const $ = selector => document.querySelector(selector);
function setText(element, text) {
  if (element.textContent !== text) element.textContent = text;
}

function showPage(focusHeading = true) {
  const pages = {panel: 'Panel general', movimiento: 'Movimiento', calibracion: 'Calibración', servos: 'Banco de servos'};
  const aliases = {servoTestCenter: 'servos', simulador: 'movimiento'};
  const hash = aliases[location.hash.slice(1)] || location.hash.slice(1);
  const page = Object.hasOwn(pages, hash) ? hash : 'panel';
  for (const section of document.querySelectorAll('main > .view')) section.hidden = section.id !== page;
  for (const link of document.querySelectorAll('nav [data-page]')) {
    if (link.dataset.page === page) link.setAttribute('aria-current', 'page');
    else link.removeAttribute('aria-current');
  }
  document.body.dataset.page = page;
  document.title = pages[page] + ' · HexaVision';
  if (focusHeading) {
    $('#' + page + ' h1').focus({preventScroll: true});
    window.scrollTo(0, 0);
  }
  window.dispatchEvent(new Event('hexavision:view'));
}

function showError(message) {
  setText($('#actionMessage'), message);
  $('#actionError').hidden = false;
}
function dismissError() {
  $('#actionError').hidden = true;
  setText($('#actionMessage'), '');
}

$('#cameraOptions').addEventListener('click', event => {
  const panel = $('#cameraSettingsPanel');
  panel.hidden = !panel.hidden;
  event.currentTarget.setAttribute('aria-expanded', String(!panel.hidden));
});
$('.skip').addEventListener('click', event => {
  event.preventDefault();
  $('.view:not([hidden]) h1').focus();
});
window.addEventListener('hashchange', () => showPage());
showPage(false);
