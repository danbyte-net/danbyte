// Danbyte setup for ServiceNow. Safe to run more than once.
// Run in System Definition > Scripts - Background, scope global, as an admin
// elevated to security_admin. Contains no password or secret.
(function () {
  var CONFIG = __DANBYTE_CONFIG__;
  var out = [];
  var role = null;
  var state = null;

  function stop(message) {
    throw new Error(message);
  }

  function isOn(value) {
    value = String(value);
    return value === '1' || value === 'true';
  }

  function find(table, field, value) {
    var gr = new GlideRecord(table);
    return gr.get(field, value) && gr.isValidRecord() ? gr : null;
  }

  function isReadRule(acl) {
    return acl.getDisplayValue('operation') === 'read' &&
      acl.getDisplayValue('type') === 'record';
  }

  function allows(acl) {
    if (!isOn(acl.getValue('active'))) return false;
    if (!acl.isValidField('decision_type')) return true;
    var decision = acl.getValue('decision_type');
    return !decision || decision === 'allow';
  }

  // By record id: ServiceNow rewrites a rule's description by itself.
  function isOurs(acl) {
    return state.rules.indexOf(String(acl.getUniqueValue())) !== -1;
  }

  // Read rules with exactly this name: Danbyte's, and one that was there.
  function readRules(name) {
    var found = { ours: null, other: null };
    var gr = new GlideRecord('sys_security_acl');
    gr.addQuery('name', name);
    gr.query();
    while (gr.next()) {
      if (gr.getValue('name') !== name || !isReadRule(gr)) continue;
      if (isOurs(gr)) {
        found.ours = gr.getUniqueValue();
      } else if (allows(gr)) {
        found.other = {
          operation: gr.getValue('operation'),
          type: gr.getValue('type'),
          decision: gr.isValidField('decision_type') && gr.getValue('decision_type')
        };
      }
    }
    return found;
  }

  function readState(text) {
    try {
      var value = JSON.parse(text.substring(CONFIG.mark.length));
      if (value && value.users && value.grants) {
        value.rules = value.rules || [];
        return value;
      }
    } catch (e) {
      // Reported below.
    }
    return stop('The description of role ' + CONFIG.role + ' was changed. ' +
      'It records what this script made. Nothing was changed.');
  }

  // The role's description records what was made, for the undo script.
  function saveState() {
    var text = CONFIG.mark + ' ' + JSON.stringify(state);
    role.setValue('description', text);
    role.update();
    role = find('sys_user_role', 'name', CONFIG.role);
    if (!role || role.getValue('description') !== text) {
      stop('Could not record what was made on role ' + CONFIG.role + '.');
    }
  }

  // Leaves the rule with Danbyte's role and no other. Returns whether it
  // had to change anything.
  function limitToRole(aclId) {
    var changed = false;
    var found = false;
    var extra = [];
    var link = new GlideRecord('sys_security_acl_role');
    link.addQuery('sys_security_acl', aclId);
    link.query();
    while (link.next()) {
      if (link.getValue('sys_security_acl') !== aclId) continue;
      if (link.getValue('sys_user_role') === role.getUniqueValue()) found = true;
      else extra.push(link.getUniqueValue());
    }
    if (!found) {
      link = new GlideRecord('sys_security_acl_role');
      link.initialize();
      link.setValue('sys_security_acl', aclId);
      link.setValue('sys_user_role', role.getUniqueValue());
      if (!link.insert()) return null;
      changed = true;
    }
    for (var i = 0; i < extra.length; i++) {
      link = find('sys_security_acl_role', 'sys_id', extra[i]);
      if (link && !link.deleteRecord()) return null;
      changed = true;
    }
    return changed;
  }

  function removeRule(aclId) {
    var gr = find('sys_security_acl', 'sys_id', aclId);
    if (gr) gr.deleteRecord();
    if (find('sys_security_acl', 'sys_id', aclId)) return false;
    state.rules.splice(state.rules.indexOf(aclId), 1);
    saveState();
    return true;
  }

  function failRule(name, aclId, reason) {
    var gone = !aclId || removeRule(aclId);
    stop('Read rule ' + name + ': ' + reason + '. ' +
      (gone ? 'The rule was not kept.' : 'Delete the unfinished rule by hand.'));
  }

  // What is wrong with Danbyte's rule, or nothing.
  function wrongWith(acl, name) {
    if (!acl) return 'it is gone after saving';
    if (acl.getValue('name') !== name) {
      return 'it was saved with the name ' + acl.getValue('name');
    }
    if (!isReadRule(acl)) return 'it was not saved as a read rule';
    return '';
  }

  function setUpRule(name) {
    var label = 'Read rule ' + name + ': ';
    var rules = readRules(name);
    if (!rules.other) {
      // A first rule at this name would take over from the parent or * rule
      // that others rely on, and lock them out.
      if (rules.ours) {
        if (!removeRule(rules.ours)) stop(label + 'could not be removed');
        out.push(label + 'REMOVED, no other rule with this name is left');
      } else {
        out.push(label + 'LEFT OUT, the instance has no rule with this name ' +
          'and a first one could lock others out');
      }
      return;
    }
    var id = rules.ours;
    var acl;
    if (!id) {
      acl = new GlideRecord('sys_security_acl');
      acl.initialize();
      acl.setValue('name', name);
      acl.setValue('operation', rules.other.operation);
      acl.setValue('type', rules.other.type);
      if (rules.other.decision) acl.setValue('decision_type', rules.other.decision);
      // Off until it has its role: a rule without one could let anyone in.
      acl.setValue('active', false);
      id = acl.insert();
      if (!id) {
        failRule(name, null, 'ServiceNow refused it; check that you are still ' +
          'elevated to security_admin');
      }
      id = String(id);
      state.rules.push(id);
      saveState();
    }
    var changed = limitToRole(id);
    if (changed === null) failRule(name, id, 'its role could not be set');
    acl = find('sys_security_acl', 'sys_id', id);
    var wrong = wrongWith(acl, name);
    if (wrong) failRule(name, id, wrong);
    if (!isOn(acl.getValue('active'))) {
      acl.setValue('active', true);
      acl.update();
      changed = true;
    }
    acl = find('sys_security_acl', 'sys_id', id);
    wrong = wrongWith(acl, name) ||
      (allows(acl) ? '' : 'it could not be turned on') ||
      (limitToRole(id) === false ? '' : 'it did not keep only its own role');
    if (wrong) failRule(name, id, wrong);
    out.push(label + (!rules.ours ? 'created' : changed ? 'updated' : 'already there'));
  }

  function setUpUser() {
    var label = 'User ' + CONFIG.user + ': ';
    var user = find('sys_user', 'user_name', CONFIG.user);
    if (!user) {
      user = new GlideRecord('sys_user');
      user.initialize();
      user.setValue('user_name', CONFIG.user);
      user.setValue('first_name', 'Danbyte');
      user.setValue('last_name', 'Sync');
      user.setValue('active', true);
      if (user.isValidField('web_service_access_only')) {
        user.setValue('web_service_access_only', true);
      }
      if (user.isValidField('identity_type')) {
        user.setDisplayValue('identity_type', 'Machine');
      }
      if (!user.insert()) stop(label + 'could not be created');
      user = find('sys_user', 'user_name', CONFIG.user);
      if (!user) stop(label + 'could not be created');
      state.users.push(user.getUniqueValue());
      saveState();
      out.push(label + 'created');
      return user;
    }
    // The OAuth form finds users by name, so a nameless one can't be picked.
    var changed = [];
    if (!user.getValue('first_name')) {
      user.setValue('first_name', 'Danbyte');
      changed.push('first name');
    }
    if (!user.getValue('last_name')) {
      user.setValue('last_name', 'Sync');
      changed.push('last name');
    }
    if (user.isValidField('identity_type')) {
      var before = user.getValue('identity_type');
      user.setDisplayValue('identity_type', 'Machine');
      if (user.getValue('identity_type') !== before) changed.push('identity type');
    }
    if (changed.length && !user.update()) stop(label + 'could not be updated');
    out.push(label + (changed.length ? 'updated ' + changed.join(', ') : 'already there'));
    if (!isOn(user.getValue('active'))) {
      out.push(label + 'INACTIVE, activate it by hand');
    }
    return user;
  }

  function grant(user, name) {
    var wanted = find('sys_user_role', 'name', name);
    var link = new GlideRecord('sys_user_has_role');
    link.addQuery('user', user.getUniqueValue());
    link.addQuery('role', wanted.getUniqueValue());
    link.query();
    if (link.next()) {
      out.push('Role ' + name + ' on the user: already there');
      return;
    }
    link = new GlideRecord('sys_user_has_role');
    link.initialize();
    link.setValue('user', user.getUniqueValue());
    link.setValue('role', wanted.getUniqueValue());
    var id = link.insert();
    if (!id) stop('Role ' + name + ' could not be given to the user');
    state.grants.push(String(id));
    saveState();
    out.push('Role ' + name + ' on the user: created');
  }

  function setUpProperty() {
    var label = 'Client credentials sign-in: ';
    var prop = find('sys_properties', 'name', CONFIG.property);
    var before = prop && prop.getValue('value');
    if (prop && before === 'true') {
      out.push(label + 'already there');
      return;
    }
    if (prop) {
      prop.setValue('value', 'true');
      if (!prop.update()) stop(label + 'could not be turned on');
    } else {
      prop = new GlideRecord('sys_properties');
      prop.initialize();
      prop.setValue('name', CONFIG.property);
      prop.setValue('type', 'boolean');
      prop.setValue('value', 'true');
      if (!prop.insert()) stop(label + 'could not be created');
    }
    if (!state.property) {
      state.property = before === null ? 'created' : 'changed';
      saveState();
    }
    out.push(label + (before === null ? 'created' : 'updated'));
  }

  // Everything that can stop the script is looked at before the first change.
  function check() {
    var i;
    if (!gs.hasRole('security_admin') ||
        !new GlideRecord('sys_security_acl').canCreate()) {
      stop('Elevate to security_admin first (your user menu > Elevate role), ' +
        'then run this again. Nothing was changed.');
    }
    var tables = ['sys_user', 'sys_user_role', 'sys_user_has_role', 'sys_properties',
      'sys_security_acl', 'sys_security_acl_role'].concat(CONFIG.tables);
    for (i = 0; i < tables.length; i++) {
      if (!new GlideRecord(tables[i]).isValid()) {
        stop('Table ' + tables[i] + ' is missing. Nothing was changed.');
      }
    }
    for (i = 0; i < CONFIG.roles.length; i++) {
      if (!find('sys_user_role', 'name', CONFIG.roles[i])) {
        stop('Role ' + CONFIG.roles[i] + ' is missing. Nothing was changed.');
      }
    }
    role = find('sys_user_role', 'name', CONFIG.role);
    if (role) {
      var text = String(role.getValue('description') || '');
      if (text.indexOf(CONFIG.mark) !== 0) {
        stop('Role ' + CONFIG.role + ' exists and was not made by this script. ' +
          'Nothing was changed.');
      }
      state = readState(text);
      // A rule somebody deleted by hand is made again.
      state.rules = state.rules.filter(function (id) {
        return find('sys_security_acl', 'sys_id', id);
      });
    }
    var user = find('sys_user', 'user_name', CONFIG.user);
    if (!user) return;
    var has = new GlideRecord('sys_user_has_role');
    has.addQuery('user', user.getUniqueValue());
    has.query();
    while (has.next()) {
      if (has.getDisplayValue('role') === 'admin') {
        stop('User ' + CONFIG.user + ' is an admin. Use a separate user for ' +
          'Danbyte. Nothing was changed.');
      }
    }
  }

  try {
    check();
    if (role) {
      out.push('Role ' + CONFIG.role + ': already there');
    } else {
      state = { users: [], grants: [], rules: [], property: '' };
      role = new GlideRecord('sys_user_role');
      role.initialize();
      role.setValue('name', CONFIG.role);
      role.setValue('description', CONFIG.mark + ' ' + JSON.stringify(state));
      if (!role.insert()) stop('Role ' + CONFIG.role + ' could not be created');
      saveState();
      out.push('Role ' + CONFIG.role + ': created');
    }
    for (var t = 0; t < CONFIG.tables.length; t++) {
      setUpRule(CONFIG.tables[t]);
      setUpRule(CONFIG.tables[t] + '.*');
    }
    var account = setUpUser();
    for (var r = 0; r < CONFIG.roles.length; r++) grant(account, CONFIG.roles[r]);
    grant(account, CONFIG.role);
    setUpProperty();
    out.push('DONE');
  } catch (e) {
    out.push('STOPPED: ' + (e.message || e));
  }
  gs.print('\n--- Danbyte setup ---\n' + out.join('\n'));
})();
