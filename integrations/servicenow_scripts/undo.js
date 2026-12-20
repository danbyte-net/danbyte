// Undoes the Danbyte setup for ServiceNow. Safe to run more than once.
// Run in System Definition > Scripts - Background, scope global, as an admin
// elevated to security_admin. Removes Danbyte's role and the read rules that
// ask for that role alone. The user and the sign-in setting are kept.
(function () {
  var CONFIG = __DANBYTE_CONFIG__;
  var out = [];
  var left = false;

  function same(a, b) {
    return String(a) === String(b);
  }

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

  // Danbyte's rules: a read rule on one of its tables, for its role alone.
  function ourRules(name, roleId) {
    var ids = [];
    var gr = new GlideRecord('sys_security_acl');
    gr.addQuery('name', name);
    gr.query();
    while (gr.next()) {
      if (!same(gr.getValue('name'), name) ||
          gr.getDisplayValue('operation') !== 'read' ||
          gr.getDisplayValue('type') !== 'record') continue;
      var mine = false;
      var others = false;
      var link = new GlideRecord('sys_security_acl_role');
      link.addQuery('sys_security_acl', gr.getUniqueValue());
      link.query();
      while (link.next()) {
        if (!same(link.getValue('sys_security_acl'), gr.getUniqueValue())) continue;
        if (same(link.getValue('sys_user_role'), roleId)) mine = true;
        else others = true;
      }
      if (mine && !others) ids.push(gr.getUniqueValue());
    }
    return ids;
  }

  function removeRules(name, roleId) {
    var ids = ourRules(name, roleId);
    for (var i = 0; i < ids.length; i++) {
      remove('sys_security_acl', ids[i], 'Read rule ' + name);
    }
  }

  function removeGrants(roleId) {
    var ids = [];
    var link = new GlideRecord('sys_user_has_role');
    link.addQuery('role', roleId);
    link.query();
    while (link.next()) {
      if (same(link.getValue('role'), roleId)) ids.push(link.getUniqueValue());
    }
    for (var i = 0; i < ids.length; i++) {
      remove('sys_user_has_role', ids[i], 'Role ' + CONFIG.role + ' on a user');
    }
  }

  // A rule that lost its last role could let anyone in, so a role that
  // somebody else's rule uses stays.
  function usedElsewhere(roleId) {
    var link = new GlideRecord('sys_security_acl_role');
    link.addQuery('sys_user_role', roleId);
    link.query();
    while (link.next()) {
      if (same(link.getValue('sys_user_role'), roleId) &&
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
    if (!role) {
      out.push('Nothing to undo');
      return;
    }
    if (String(role.getValue('description') || '').indexOf(CONFIG.mark) !== 0) {
      out.push('STOPPED: Role ' + CONFIG.role + ' was not made by the setup ' +
        'script. Nothing was changed.');
      return;
    }
    var roleId = role.getUniqueValue();
    for (var i = 0; i < CONFIG.tables.length; i++) {
      removeRules(CONFIG.tables[i], roleId);
      removeRules(CONFIG.tables[i] + '.*', roleId);
    }
    if (left) {
      out.push('Role ' + CONFIG.role + ': kept, run this again');
    } else if (usedElsewhere(roleId)) {
      left = true;
      out.push('Role ' + CONFIG.role + ': KEPT, another access rule uses it');
    } else {
      removeGrants(roleId);
      remove('sys_user_role', roleId, 'Role ' + CONFIG.role);
    }
    out.push('User ' + CONFIG.user + ': kept, delete it if nothing else uses it');
    out.push('Client credentials sign-in: kept, other integrations may use it');
    out.push(left ? 'NOT FINISHED' : 'DONE');
  }

  try {
    run();
  } catch (e) {
    out.push('STOPPED: ' + (e.message || e));
  }
  gs.print('\n--- Danbyte undo ---\n' + out.join('\n'));
})();
