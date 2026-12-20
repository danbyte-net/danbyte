// Undoes the Danbyte setup for ServiceNow. Safe to run more than once.
// Run in System Definition > Scripts - Background, scope global, as an admin
// elevated to security_admin. Removes only what the setup script made.
(function () {
  var CONFIG = __DANBYTE_CONFIG__;
  var out = [];
  var left = false;

  function find(table, field, value) {
    var gr = new GlideRecord(table);
    return gr.get(field, value) && gr.isValidRecord() ? gr : null;
  }

  function remove(table, id, label) {
    var gr = find(table, 'sys_id', id);
    if (!gr) {
      out.push(label + ': already gone');
      return;
    }
    gr.deleteRecord();
    if (find(table, 'sys_id', id)) {
      left = true;
      out.push(label + ': COULD NOT BE REMOVED');
    } else {
      out.push(label + ': removed');
    }
  }

  function readState(role) {
    var text = String(role.getValue('description') || '');
    if (text.indexOf(CONFIG.mark) !== 0) return null;
    try {
      var value = JSON.parse(text.substring(CONFIG.mark.length));
      if (value && value.users && value.grants) return value;
    } catch (e) {
      // Reported by the caller.
    }
    return null;
  }

  function removeRules() {
    var rules = [];
    var gr = new GlideRecord('sys_security_acl');
    gr.addQuery('description', CONFIG.mark);
    gr.query();
    while (gr.next()) {
      if (gr.getValue('description') === CONFIG.mark) {
        rules.push({ id: gr.getUniqueValue(), name: gr.getValue('name') });
      }
    }
    for (var i = 0; i < rules.length; i++) {
      remove('sys_security_acl', rules[i].id, 'Read rule ' + rules[i].name);
    }
  }

  function undoProperty(made) {
    var label = 'Client credentials sign-in';
    var prop = find('sys_properties', 'name', CONFIG.property);
    if (!made) {
      out.push(label + ': kept, it was on before');
    } else if (!prop || prop.getValue('value') !== 'true') {
      out.push(label + ': already off');
    } else if (made === 'created') {
      remove('sys_properties', prop.getUniqueValue(), label);
    } else {
      prop.setValue('value', 'false');
      if (prop.update()) {
        out.push(label + ': turned off');
      } else {
        left = true;
        out.push(label + ': COULD NOT BE TURNED OFF');
      }
    }
  }

  // A rule that lost its last role could let anyone in, so a role that
  // somebody else's rule uses stays.
  function usedElsewhere(roleId) {
    var link = new GlideRecord('sys_security_acl_role');
    link.addQuery('sys_user_role', roleId);
    link.query();
    while (link.next()) {
      if (link.getValue('sys_user_role') === roleId &&
          find('sys_security_acl', 'sys_id', link.getValue('sys_security_acl'))) {
        return true;
      }
    }
    return false;
  }

  function run() {
    if (!gs.hasRole('security_admin') ||
        !new GlideRecord('sys_security_acl').canCreate()) {
      out.push('STOPPED: Elevate to security_admin first (your user menu > ' +
        'Elevate role), then run this again. Nothing was changed.');
      return;
    }
    var role = find('sys_user_role', 'name', CONFIG.role);
    var state = role && readState(role);
    if (role && !state) {
      out.push('STOPPED: Role ' + CONFIG.role + ' does not say what the setup ' +
        'script made. Nothing was changed.');
      return;
    }
    removeRules();
    if (!role) {
      out.push(out.length ? 'DONE' : 'Nothing to undo');
      return;
    }
    var i;
    for (i = 0; i < state.grants.length; i++) {
      remove('sys_user_has_role', state.grants[i], 'Role on the user');
    }
    for (i = 0; i < state.users.length; i++) {
      var user = find('sys_user', 'sys_id', state.users[i]);
      remove('sys_user', state.users[i],
        'User' + (user ? ' ' + user.getValue('user_name') : ''));
    }
    if (!state.users.length) out.push('User: kept, it was there before');
    undoProperty(state.property);
    // The role records what was made, so it goes last.
    if (left) {
      out.push('Role ' + CONFIG.role + ': kept, run this again');
    } else if (usedElsewhere(role.getUniqueValue())) {
      left = true;
      out.push('Role ' + CONFIG.role + ': KEPT, another access rule uses it');
    } else {
      remove('sys_user_role', role.getUniqueValue(), 'Role ' + CONFIG.role);
    }
    out.push(left ? 'NOT FINISHED' : 'DONE');
  }

  try {
    run();
  } catch (e) {
    out.push('STOPPED: ' + (e.message || e));
  }
  gs.print('\n--- Danbyte undo ---\n' + out.join('\n'));
})();
