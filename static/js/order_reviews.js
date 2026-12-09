(() => {
  const ratingCaptions = {
    1: 'Kurang puas',
    2: 'Bisa lebih baik',
    3: 'Cukup baik',
    4: 'Puas!',
    5: 'Istimewa!',
  };

  document.querySelectorAll('[data-review-open]').forEach((button) => {
    button.addEventListener('click', () => {
      const dialog = document.getElementById(button.dataset.reviewDialog);
      if (!dialog) return;
      dialog.showModal();
      dialog.querySelector('input[name="rating"]')?.focus();
    });
  });

  document.querySelectorAll('.review-dialog').forEach((dialog) => {
    dialog.querySelector('[data-review-close]')?.addEventListener('click', () => dialog.close());

    dialog.addEventListener('click', (event) => {
      if (event.target === dialog) dialog.close();
    });

    const form = dialog.querySelector('form');
    const comment = form?.querySelector('[data-review-comment]');
    const count = form?.querySelector('[data-review-count]');
    const caption = form?.querySelector('[data-rating-caption]');

    comment?.addEventListener('input', () => {
      if (count) count.textContent = String(comment.value.length);
    });

    form?.querySelectorAll('input[name="rating"]').forEach((input) => {
      input.addEventListener('change', () => {
        if (caption) caption.textContent = ratingCaptions[input.value] || 'Pilih ratingmu';
      });
    });

    dialog.addEventListener('close', () => {
      form?.reset();
      if (count) count.textContent = '0';
      if (caption) caption.textContent = 'Pilih ratingmu';
    });
  });
})();
