/* Загружается до отрисовки страницы: решает, нужен ли облегчённый режим (класс "lite" на <html>).
   Режим «авто» включает его на слабых устройствах и при экономии трафика; пользователь может
   переключить вручную (кнопка в подвале), выбор хранится в localStorage. */
(function () {
  var d = document.documentElement, mode = 'auto', c = navigator.connection || {};
  try { mode = localStorage.getItem('perf') || 'auto'; } catch (e) {}
  var weak = (navigator.deviceMemory && navigator.deviceMemory <= 4) ||
             (navigator.hardwareConcurrency && navigator.hardwareConcurrency <= 4) ||
             c.saveData === true || /(^|-)2g$/.test(c.effectiveType || '');
  var lite = mode === 'lite' || (mode === 'auto' && !!weak);
  d.dataset.perf = mode;
  if (lite) d.classList.add('lite');
})();
