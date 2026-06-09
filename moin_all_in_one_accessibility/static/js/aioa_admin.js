/**
 * aioa_admin.js
 * =============
 * Interactive behaviour for the AIOA admin settings page in MoinMoin.
 *
 * Mirrors Django's:
 *   aioa_accessibility.js — toggle position/size sub-panels
 *   aioa_icon_sync.js     — sync icon-size preview when icon type changes
 *
 * On Save:
 *   1. POSTs form to Flask /save route (saves JSON + calls widget-setting-update-platform server-side)
 *   2. Shows status indicator
 */

(function () {
  'use strict';

  function $(sel, ctx) { return (ctx || document).querySelector(sel); }
  function $$(sel, ctx) { return Array.from((ctx || document).querySelectorAll(sel)); }

  /* ── Color preview live update ── */
  var colorInput   = $('#aioa_color_code');
  var colorPreview = $('#color-preview');

  if (colorInput && colorPreview) {
    colorInput.addEventListener('input', function () {
      var val = colorInput.value.replace(/^#/, '');
      if (/^[0-9A-Fa-f]{3,6}$/.test(val)) {
        colorPreview.style.background = '#' + val;
      }
    });
  }

  /* ── Precise position panel toggle (mirrors aioa_accessibility.js toggleFields) ── */
  var posToggle    = $('#enable_widget_icon_position');
  var customPosBox = $('#custom-pos-fields');
  var stdPosField  = $('#std-pos-field');

  function syncPositionPanel() {
    if (!posToggle) return;
    if (customPosBox) customPosBox.style.display = posToggle.checked ? '' : 'none';
    if (stdPosField)  stdPosField.style.display  = posToggle.checked ? 'none' : '';
  }
  if (posToggle) {
    posToggle.addEventListener('change', syncPositionPanel);
    syncPositionPanel();
  }

  /* ── Custom icon size panel toggle ── */
  var sizeToggle    = $('#enable_icon_custom_size');
  var customSizeBox = $('#custom-size-field');
  var stdSizeField  = $('#std-size-field');

  function syncSizePanel() {
    if (!sizeToggle) return;
    if (customSizeBox) customSizeBox.style.display = sizeToggle.checked ? '' : 'none';
    if (stdSizeField)  stdSizeField.style.display  = sizeToggle.checked ? 'none' : '';
  }
  if (sizeToggle) {
    sizeToggle.addEventListener('change', syncSizePanel);
    syncSizePanel();
  }

  /* ═══════════════════════════════════════════════════════════════════
     ICON TYPE GRID — mirrors aioa_icon_sync.js
     When a type tile is clicked:
       1. Move .selected to the clicked tile
       2. Update every icon-SIZE tile's <img src> to the new icon URL
          (keep each tile's own width/height — only src changes)
       3. Update the preview-bar tile
   ═══════════════════════════════════════════════════════════════════ */
  var iconTypeTiles = $$('.aioa-icon-option');

  iconTypeTiles.forEach(function (tile) {
    tile.addEventListener('click', function () {
      // Deselect all type tiles
      iconTypeTiles.forEach(function (t) { t.classList.remove('selected'); });
      tile.classList.add('selected');

      // Sync hidden radio
      var radio = tile.querySelector('input[type="radio"]');
      if (radio) radio.checked = true;

      // Get the new icon URL from this tile's <img>
      var typeImg = tile.querySelector('img');
      if (!typeImg) return;
      var newSrc = typeImg.src;

      // Update every icon-SIZE tile's image src (preserve individual sizes — mirrors aioa_icon_sync.js)
      $$('.aioa-icon-size-option').forEach(function (sizeTile) {
        var sizeImg = sizeTile.querySelector('img.aioa-icon-img-size');
        if (sizeImg) sizeImg.src = newSrc;
      });

      // Update preview tile
      var previewIcon = $('#preview-icon');
      if (previewIcon) previewIcon.src = newSrc;
    });
  });

  /* ═══════════════════════════════════════════════════════════════════
     ICON SIZE GRID — mirrors aioa_icon_sync.js size section
   ═══════════════════════════════════════════════════════════════════ */
  var iconSizeTiles = $$('.aioa-icon-size-option');

  iconSizeTiles.forEach(function (tile) {
    tile.addEventListener('click', function () {
      iconSizeTiles.forEach(function (t) { t.classList.remove('selected'); });
      tile.classList.add('selected');
      var radio = tile.querySelector('input[type="radio"]');
      if (radio) radio.checked = true;
    });
  });

  /* ── Position dropdown → preview label ── */
  var placeSelect = $('#aioa_place');
  var previewPos  = $('#preview-pos');
  if (placeSelect) {
    placeSelect.addEventListener('change', function () {
      if (previewPos) {
        previewPos.textContent = placeSelect.options[placeSelect.selectedIndex].text;
      }
    });
  }

  /* ═══════════════════════════════════════════════════════════════════
     SAVE — intercept form submit
     1. POST to Flask /save  (server saves JSON + calls widget-setting-update-platform)
     2. Show status + redirect
   ═══════════════════════════════════════════════════════════════════ */
  var theForm    = $('#aioa-settings-form');
  var saveBtn    = $('#aioa-save-btn');
  var saveStatus = $('#aioa-save-status');

  function setStatus(state, msg) {
    if (!saveStatus) return;
    saveStatus.className = 'aioa-save-status ' + state;
    saveStatus.textContent = msg;
  }

  if (theForm && saveBtn) {
    theForm.addEventListener('submit', function (e) {
      e.preventDefault();
      saveBtn.disabled = true;
      setStatus('saving', '⏳ Saving…');

      var formData = new FormData(theForm);

      // POST to Flask save route
      fetch(theForm.action, {
        method: 'POST',
        body: formData,
      })
      .then(function (res) {
        if (!res.ok) throw new Error('Save failed (HTTP ' + res.status + ')');
        return res;
      })
      .then(function () {
        setStatus('success', '✅ Settings saved!');
        saveBtn.disabled = false;
        // Redirect back to settings page (shows flash message)
        var redirectUrl = theForm.dataset.indexUrl || theForm.action.replace(/\/save\/?$/, '/');
        setTimeout(function () { window.location.href = redirectUrl; }, 600);
      })
      .catch(function (err) {
        console.error('[AIOA] Save error:', err);
        setStatus('error', '❌ Save failed — please try again.');
        saveBtn.disabled = false;
      });
    });
  }

})();
