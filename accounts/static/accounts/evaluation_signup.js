(() => {
  const courseSelect = document.getElementById('course-select');
  if (!courseSelect) return;
  const data = JSON.parse(document.getElementById('signup-calendar-data').textContent);
  const input = document.getElementById('preferred-date');
  const calendar = document.getElementById('observation-calendar');
  const days = document.getElementById('calendar-days');
  const monthLabel = document.getElementById('calendar-month');
  const selection = document.getElementById('calendar-selection');
  const previous = document.getElementById('calendar-previous');
  const next = document.getElementById('calendar-next');
  const submit = document.getElementById('signup-submit');
  const parseDate = value => {
    const [year, month, day] = value.split('-').map(Number);
    return new Date(year, month - 1, day);
  };
  const isoDate = date => `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`;
  const monthKey = date => date.getFullYear() * 12 + date.getMonth();
  const minimum = parseDate(data.min_date);
  const maximum = parseDate(data.max_date);
  const initial = /^\d{4}-\d{2}-\d{2}$/.test(input.value) ? parseDate(input.value) : minimum;
  let month = new Date(initial.getFullYear(), initial.getMonth(), 1);
  if (monthKey(month) < monthKey(minimum) || monthKey(month) > monthKey(maximum)) {
    month = new Date(minimum.getFullYear(), minimum.getMonth(), 1);
  }
  const selectedCourse = () => data.courses.find(course => String(course.id) === courseSelect.value);

  function render() {
    const course = selectedCourse();
    const available = new Set(course ? course.dates : []);
    const valid = available.has(input.value);
    const unchanged = submit.dataset.editing === 'true' && courseSelect.value === data.original_course && input.value === data.original_date;
    submit.disabled = submit.dataset.allowed !== 'true' || !valid || unchanged;
    if (!course) selection.textContent = 'Choose a course to see available days.';
    else if (!available.size) selection.textContent = 'No upcoming meeting days are available. Ask the committee to confirm this course’s schedule.';
    else if (valid) selection.textContent = `Preferred day: ${parseDate(input.value).toLocaleDateString('en-US', {weekday: 'long', month: 'long', day: 'numeric', year: 'numeric'})}`;
    else selection.textContent = 'Choose a highlighted day for your observation.';
    monthLabel.textContent = month.toLocaleDateString('en-US', {month: 'long', year: 'numeric'});
    previous.disabled = monthKey(month) <= monthKey(minimum);
    next.disabled = monthKey(month) >= monthKey(maximum);
    days.replaceChildren();
    for (let blank = 0; blank < month.getDay(); blank += 1) {
      const spacer = document.createElement('span');
      spacer.setAttribute('aria-hidden', 'true');
      days.append(spacer);
    }
    const count = new Date(month.getFullYear(), month.getMonth() + 1, 0).getDate();
    for (let day = 1; day <= count; day += 1) {
      const date = new Date(month.getFullYear(), month.getMonth(), day);
      const value = isoDate(date);
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'calendar-day';
      button.textContent = String(day);
      button.dataset.date = value;
      button.disabled = submit.dataset.allowed !== 'true' || !available.has(value);
      button.classList.toggle('is-selected', value === input.value && valid);
      button.classList.toggle('is-today', value === data.today);
      button.setAttribute('aria-pressed', String(value === input.value && valid));
      button.setAttribute('aria-label', date.toLocaleDateString('en-US', {weekday: 'long', month: 'long', day: 'numeric', year: 'numeric'}));
      if (value === data.today) button.setAttribute('aria-current', 'date');
      button.addEventListener('click', () => {
        input.value = value;
        render();
        days.querySelector(`[data-date="${value}"]`).focus();
      });
      days.append(button);
    }
  }

  courseSelect.addEventListener('change', () => {
    input.value = '';
    const course = selectedCourse();
    const first = course && course.dates.length ? parseDate(course.dates[0]) : minimum;
    month = new Date(first.getFullYear(), first.getMonth(), 1);
    render();
  });
  previous.addEventListener('click', () => { month.setMonth(month.getMonth() - 1); render(); });
  next.addEventListener('click', () => { month.setMonth(month.getMonth() + 1); render(); });
  input.type = 'hidden';
  input.required = false;
  document.getElementById('date-fallback').hidden = true;
  calendar.hidden = false;
  render();
})();
