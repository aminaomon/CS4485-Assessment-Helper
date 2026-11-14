(() => {
  const courseSelect = document.getElementById('course-select');
  if (!courseSelect) return;
  const data = JSON.parse(document.getElementById('signup-calendar-data').textContent);
  const availabilityInput = document.getElementById('availability-options');
  const calendar = document.getElementById('observation-calendar');
  const days = document.getElementById('calendar-days');
  const monthLabel = document.getElementById('calendar-month');
  const previous = document.getElementById('calendar-previous');
  const next = document.getElementById('calendar-next');
  const submit = document.getElementById('signup-submit');
  const placeholder = document.getElementById('course-calendar-placeholder');
  const selectedPanel = document.getElementById('selected-day-panel');
  const selectedDayHeading = document.getElementById('selected-day-heading');
  const selectedDayCopy = document.getElementById('selected-day-copy');
  const meetingPreviews = document.getElementById('meeting-previews');
  const selectedList = document.getElementById('selected-options-list');
  const selectedEmpty = document.getElementById('selected-options-empty');
  const selectedCount = document.getElementById('selected-options-count');
  const inlineCount = document.getElementById('selected-choice-count');
  const courseSummary = document.getElementById('selected-course-summary');

  const parseDate = value => {
    const [year, month, day] = value.split('-').map(Number);
    return new Date(year, month - 1, day);
  };
  const isoDate = date => `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`;
  const monthKey = date => date.getFullYear() * 12 + date.getMonth();
  const formatDate = value => parseDate(value).toLocaleDateString('en-US', {weekday: 'short', month: 'short', day: 'numeric'});
  const formatLongDate = value => parseDate(value).toLocaleDateString('en-US', {weekday: 'long', month: 'long', day: 'numeric', year: 'numeric'});
  const minimum = parseDate(data.min_date);
  const maximum = parseDate(data.max_date);
  const selectedCourse = () => data.courses.find(course => String(course.id) === courseSelect.value);
  const originalOptions = Array.isArray(data.original_options) ? data.original_options : [];
  let selectedChoices = originalOptions.map(option => ({date: option.date, time: option.time, location: option.location}));
  let selectedDay = selectedChoices[0]?.date || '';
  const initial = selectedDay ? parseDate(selectedDay) : minimum;
  let month = new Date(initial.getFullYear(), initial.getMonth(), 1);

  function choiceKey(choice) { return `${choice.date}|${choice.time}|${choice.location}`; }
  function optionsEqual(a, b) {
    if (a.length !== b.length) return false;
    const left = a.map(choiceKey).sort();
    const right = b.map(choiceKey).sort();
    return left.every((value, index) => value === right[index]);
  }

  function renderSelectionSummary() {
    const course = selectedCourse();
    availabilityInput.value = JSON.stringify(selectedChoices);
    selectedCount.textContent = `${selectedChoices.length}/3`;
    inlineCount.textContent = `${selectedChoices.length} of 3 selected`;
    courseSummary.textContent = course ? `${course.label} · ${course.title}` : 'Not selected';
    selectedEmpty.hidden = selectedChoices.length > 0;
    selectedList.replaceChildren();
    selectedChoices.forEach((choice, index) => {
      const card = document.createElement('div');
      card.className = 'selected-option';
      const row = document.createElement('div');
      row.className = 'workflow-section-heading';
      const title = document.createElement('strong');
      title.textContent = `Option ${index + 1}`;
      const remove = document.createElement('button');
      remove.type = 'button';
      remove.className = 'remove-choice';
      remove.setAttribute('aria-label', `Remove option ${index + 1}`);
      remove.textContent = '×';
      remove.addEventListener('click', () => {
        selectedChoices = selectedChoices.filter(item => choiceKey(item) !== choiceKey(choice));
        render();
      });
      row.append(title, remove);
      const date = document.createElement('p');
      date.textContent = formatDate(choice.date);
      const detail = document.createElement('p');
      detail.textContent = `${choice.time} · ${choice.location}`;
      card.append(row, date, detail);
      selectedList.append(card);
    });
    const unchanged = submit.dataset.editing === 'true' && courseSelect.value === data.original_course && optionsEqual(selectedChoices, originalOptions);
    submit.disabled = submit.dataset.allowed !== 'true' || !course || selectedChoices.length === 0 || unchanged;
  }

  function renderSelectedDay() {
    const course = selectedCourse();
    meetingPreviews.replaceChildren();
    if (!course || !selectedDay) {
      selectedPanel.hidden = true;
      return;
    }
    selectedPanel.hidden = false;
    selectedDayHeading.textContent = formatLongDate(selectedDay);
    const meetings = (course.meetings || {})[selectedDay] || [];
    const remaining = 3 - selectedChoices.length;
    const full = remaining <= 0;
    selectedDayCopy.classList.toggle('is-limit', full && meetings.length > 0);
    if (!meetings.length) selectedDayCopy.textContent = 'This course is not scheduled to meet on this date.';
    else if (full) selectedDayCopy.textContent = 'You have chosen 3 of 3 times. Remove one (× in the list) to choose a different time.';
    else selectedDayCopy.textContent = `Choose up to ${remaining} more class time${remaining === 1 ? '' : 's'}. You can propose up to 3 in total.`;
    meetings.forEach(meeting => {
      const choice = {date: selectedDay, time: meeting.time, location: meeting.location};
      const selected = selectedChoices.some(item => choiceKey(item) === choiceKey(choice));
      const disabled = !selected && selectedChoices.length >= 3;
      const button = document.createElement('button');
      button.type = 'button';
      button.className = `meeting-preview meeting-choice${selected ? ' selected' : ''}`;
      button.disabled = disabled;
      button.setAttribute('aria-pressed', selected ? 'true' : 'false');
      if (disabled) button.title = 'You already chose 3 times. Remove one to choose this time.';
      const time = document.createElement('strong');
      time.textContent = meeting.time;
      const location = document.createElement('p');
      location.textContent = meeting.timezone ? `${meeting.location} · ${meeting.timezone}` : meeting.location;
      const mark = document.createElement('span');
      mark.className = 'meeting-choice-mark';
      mark.textContent = selected ? '✓' : '';
      button.append(time, location, mark);
      button.addEventListener('click', () => {
        if (selected) selectedChoices = selectedChoices.filter(item => choiceKey(item) !== choiceKey(choice));
        else if (selectedChoices.length < 3) selectedChoices.push(choice);
        render();
      });
      meetingPreviews.append(button);
    });
  }

  function renderCalendar() {
    const course = selectedCourse();
    calendar.hidden = !course;
    placeholder.hidden = Boolean(course);
    monthLabel.textContent = month.toLocaleDateString('en-US', {month: 'long', year: 'numeric'});
    previous.disabled = monthKey(month) <= monthKey(minimum);
    next.disabled = monthKey(month) >= monthKey(maximum);
    days.replaceChildren();
    if (!course) return;
    const available = new Set(course.dates || []);
    for (let blank = 0; blank < month.getDay(); blank += 1) {
      const spacer = document.createElement('span');
      spacer.className = 'calendar-spacer';
      spacer.setAttribute('aria-hidden', 'true');
      days.append(spacer);
    }
    const count = new Date(month.getFullYear(), month.getMonth() + 1, 0).getDate();
    for (let day = 1; day <= count; day += 1) {
      const date = new Date(month.getFullYear(), month.getMonth(), day);
      const value = isoDate(date);
      const inRange = date >= minimum && date <= maximum;
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'calendar-day';
      button.disabled = !inRange || submit.dataset.allowed !== 'true';
      button.dataset.date = value;
      const chosen = selectedChoices.filter(choice => choice.date === value).length;
      // Focus (the day being viewed) is a neutral outline; only days holding a chosen time get the "selected" style.
      button.classList.toggle('is-focused', selectedDay === value);
      button.classList.toggle('has-choice', chosen > 0);
      button.setAttribute('aria-label', `${formatLongDate(value)}${chosen ? `, ${chosen} time${chosen === 1 ? '' : 's'} chosen` : ''}`);
      const number = document.createElement('span');
      number.className = 'calendar-day-number';
      number.textContent = String(day);
      button.append(number);
      if (available.has(value)) {
        const marker = document.createElement('span');
        marker.className = 'calendar-class-marker';
        marker.innerHTML = '<span class="calendar-class-dot"></span><span class="calendar-class-label">Class</span>';
        button.append(marker);
      }
      if (chosen) {
        const badge = document.createElement('span');
        badge.className = 'calendar-choice-count';
        badge.textContent = String(chosen);
        button.append(badge);
      }
      button.addEventListener('click', () => { selectedDay = value; render(); });
      days.append(button);
    }
    const remaining = (7 - (days.children.length % 7)) % 7;
    for (let index = 0; index < remaining; index += 1) {
      const spacer = document.createElement('span');
      spacer.className = 'calendar-spacer';
      spacer.setAttribute('aria-hidden', 'true');
      days.append(spacer);
    }
  }

  function render() {
    renderCalendar();
    renderSelectedDay();
    renderSelectionSummary();
  }

  courseSelect.addEventListener('change', () => {
    selectedChoices = [];
    selectedDay = '';
    const course = selectedCourse();
    const first = course && course.dates.length ? parseDate(course.dates[0]) : minimum;
    month = new Date(first.getFullYear(), first.getMonth(), 1);
    render();
  });
  previous.addEventListener('click', () => { month = new Date(month.getFullYear(), month.getMonth() - 1, 1); selectedDay = ''; render(); });
  next.addEventListener('click', () => { month = new Date(month.getFullYear(), month.getMonth() + 1, 1); selectedDay = ''; render(); });
  render();
})();
