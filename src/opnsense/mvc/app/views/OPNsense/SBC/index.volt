{#
 # Copyright (C) 2026 KSA Technologies, LLC
 # All rights reserved.
 #
 # Redistribution and use in source and binary forms, with or without
 # modification, are permitted provided that the following conditions are met:
 #
 # 1. Redistributions of source code must retain the above copyright notice,
 #    this list of conditions and the following disclaimer.
 #
 # 2. Redistributions in binary form must reproduce the above copyright
 #    notice, this list of conditions and the following disclaimer in the
 #    documentation and/or other materials provided with the distribution.
 #
 # THIS SOFTWARE IS PROVIDED ``AS IS'' AND ANY EXPRESS OR IMPLIED WARRANTIES,
 # INCLUDING, BUT NOT LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY
 # AND FITNESS FOR A PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE
 # AUTHOR BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY,
 # OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF
 # SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS
 # INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN
 # CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE)
 # ARISING IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE
 # POSSIBILITY OF SUCH DAMAGE.
 #}

<script>
    $(document).ready(function () {
        // The settings model is shown as three forms, one per tab (#153).
        const forms = ['frm_general', 'frm_security', 'frm_dialling'];
        mapDataToFormUI({
            'frm_general': '/api/sbc/settings/get',
            'frm_security': '/api/sbc/settings/get',
            'frm_dialling': '/api/sbc/settings/get'
        }).done(function () {
            formatTokenizersUI();
            $('.selectpicker').selectpicker('refresh');
        });

        $('#{{ formGridTrunk['table_id'] }}').UIBootgrid({
            search: '/api/sbc/settings/search_trunk',
            get: '/api/sbc/settings/get_trunk/',
            set: '/api/sbc/settings/set_trunk/',
            add: '/api/sbc/settings/add_trunk/',
            del: '/api/sbc/settings/del_trunk/',
            toggle: '/api/sbc/settings/toggle_trunk/'
        });

        updateServiceControlUI('sbc');
        window.sbcKillSwitch.refresh();

        // Apply = save the General, Security and Dialling tabs in one request,
        // then render the templates and start, restart or stop Kamailio and
        // rtpproxy to match (FR-SBC-SVC-0001). One request means one
        // validation and one config change. Trunk edits are saved by their
        // dialog and take effect on Apply.
        $('#reconfigureAct').SimpleActionButton({
            onPreAction: function () {
                const dfObj = new $.Deferred();
                const data = {};
                forms.forEach(function (form) {
                    $.extend(true, data, getFormData(form));
                });
                ajaxCall('/api/sbc/settings/set', data, function (result, status) {
                    const errors = (status === 'success' && result) ? result.validations : undefined;
                    forms.forEach(function (form) {
                        handleFormValidation(form, errors);
                    });
                    if (status !== 'success' || !result || result.result !== 'saved') {
                        // Show the first tab with a field in error.
                        const bad = forms.find(function (form) {
                            return $('#' + form).find('.has-error').length > 0;
                        });
                        if (bad) {
                            $('a[href="#' + $('#' + bad).closest('.tab-pane').attr('id') + '"]').tab('show');
                        }
                        dfObj.reject();
                        return;
                    }
                    dfObj.resolve();
                });
                return dfObj;
            },
            onAction: function () {
                updateServiceControlUI('sbc');
            }
        });

        // Tabs follow the URL, so Services > SBC > Trunks (/ui/sbc#trunks)
        // opens the Trunks tab, from another page or from this one (#153).
        function showTabFromHash() {
            if (window.location.hash !== '') {
                $('#maintabs a[href="' + window.location.hash + '"]').tab('show');
            }
        }
        showTabFromHash();
        $(window).on('hashchange', showTabFromHash);
        $('#maintabs a').on('shown.bs.tab', function (e) {
            history.replaceState(null, '', e.target.hash);
        });
    });
</script>

<div class="alert alert-info" role="alert">
    {{ lang._('os-sbc is in early development and not yet for production use. When enabled, carrier calls and remote phones reach the PBX through the SBC, the PBX calls out through your trunks, call audio is relayed, and addresses that keep failing to log in to the PBX are banned. The PBX needs a few settings for this (runbook RB-SBC-0004). Progress and known limits: %sgithub.com/TheGrandWazoo/os-SBC%s.') | format('<a href="https://github.com/TheGrandWazoo/os-SBC" target="_blank" rel="noopener noreferrer">', '</a>') }}
</div>

{{ partial('OPNsense/SBC/restart') }}
{{ partial('OPNsense/SBC/killswitch') }}

<ul class="nav nav-tabs" data-tabs="tabs" id="maintabs">
    <li class="active"><a data-toggle="tab" href="#general">{{ lang._('General') }}</a></li>
    <li><a data-toggle="tab" href="#trunks">{{ lang._('Trunks') }}</a></li>
    <li><a data-toggle="tab" href="#security">{{ lang._('Security') }}</a></li>
    <li><a data-toggle="tab" href="#dialling">{{ lang._('Dialling') }}</a></li>
</ul>

<div class="tab-content content-box">
    <div id="general" class="tab-pane fade in active">
        {{ partial('layout_partials/base_form', ['fields': generalForm, 'id': 'frm_general']) }}
    </div>
    <div id="trunks" class="tab-pane fade in">
        {{ partial('layout_partials/base_bootgrid_table', formGridTrunk) }}
    </div>
    <div id="security" class="tab-pane fade in">
        {{ partial('layout_partials/base_form', ['fields': securityForm, 'id': 'frm_security']) }}
    </div>
    <div id="dialling" class="tab-pane fade in">
        {{ partial('layout_partials/base_form', ['fields': diallingForm, 'id': 'frm_dialling']) }}
    </div>
</div>

{{ partial('layout_partials/base_apply_button', {'data_endpoint': '/api/sbc/service/reconfigure'}) }}
{{ partial('layout_partials/base_dialog', ['fields': formDialogTrunk, 'id': formGridTrunk['edit_dialog_id'], 'label': lang._('Edit trunk')]) }}
