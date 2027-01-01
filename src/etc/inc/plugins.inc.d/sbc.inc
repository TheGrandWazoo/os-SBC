<?php

/*
 * Copyright (C) 2026 KSA Technologies, LLC
 * All rights reserved.
 *
 * Redistribution and use in source and binary forms, with or without
 * modification, are permitted provided that the following conditions are met:
 *
 * 1. Redistributions of source code must retain the above copyright notice,
 *    this list of conditions and the following disclaimer.
 *
 * 2. Redistributions in binary form must reproduce the above copyright
 *    notice, this list of conditions and the following disclaimer in the
 *    documentation and/or other materials provided with the distribution.
 *
 * THIS SOFTWARE IS PROVIDED ``AS IS'' AND ANY EXPRESS OR IMPLIED WARRANTIES,
 * INCLUDING, BUT NOT LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY
 * AND FITNESS FOR A PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE
 * AUTHOR BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY,
 * OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF
 * SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS
 * INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN
 * CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE)
 * ARISING IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE
 * POSSIBILITY OF SUCH DAMAGE.
 */

/**
 * Kamailio and rtpproxy in System > Diagnostics > Services and the dashboard,
 * with start, stop and restart routed through configd (FR-SBC-SVC-0001).
 */
/**
 * Firewall rules for the SBC (FR-SBC-MEDIA-0002, DES-SBC-0001 section 8),
 * from plain settings so the list can be tested without OPNsense.
 *
 * The carrier media range (ADR-SBC-0020, #107) gets a rule only when an
 * enabled trunk lists media networks, and is open to those networks only:
 * its relay latches to the first packet, so no one else may reach it.
 *
 * @param array $settings general settings: enabled, firewall_rules,
 *                        external_interface, sip_port, rtp_port_min, rtp_port_max,
 *                        carrier_rtp_port_min, carrier_rtp_port_max,
 *                        tls_enabled, tls_port, and
 *                        media_networks: the enabled trunks' media networks
 * @return array rule definitions for registerFilterRule()
 */
function sbc_firewall_rules(array $settings)
{
    if (($settings['enabled'] ?? '0') !== '1' || ($settings['firewall_rules'] ?? '1') !== '1') {
        return [];
    }
    $interface = $settings['external_interface'] ?? '';
    $sip = $settings['sip_port'] ?? '';
    $min = $settings['rtp_port_min'] ?? '';
    $max = $settings['rtp_port_max'] ?? '';
    if ($interface === '' || !ctype_digit($sip) || !ctype_digit($min) || !ctype_digit($max)) {
        return [];
    }

    $base = [
        'interface' => $interface,
        'direction' => 'in',
        'ipprotocol' => 'inet',
        'to' => '(self)',
        'statetype' => 'keep',
        'quick' => true,
        '#ref' => 'ui/sbc',
    ];

    $rules = [
        $base + ['protocol' => 'tcp/udp', 'to_port' => $sip, 'descr' => 'os-sbc: SIP'],
        $base + ['protocol' => 'udp', 'to_port' => $min . ':' . $max, 'descr' => 'os-sbc: media relay'],
    ];

    // SIP over TLS (ADR-SBC-0021 D-9), only while it is on.
    $tls = $settings['tls_port'] ?? '';
    if (($settings['tls_enabled'] ?? '0') === '1' && ctype_digit($tls)) {
        $rules[] = $base + ['protocol' => 'tcp', 'to_port' => $tls, 'descr' => 'os-sbc: SIP over TLS'];
    }

    $cmin = $settings['carrier_rtp_port_min'] ?? '';
    $cmax = $settings['carrier_rtp_port_max'] ?? '';
    $sources = [];
    foreach ($settings['media_networks'] ?? [] as $network) {
        // Each value becomes a pf source: IPv4 network or address only.
        if (
            is_string($network) &&
            preg_match('/^(\d{1,3}\.){3}\d{1,3}(\/\d{1,2})?$/D', $network) &&
            !in_array($network, $sources, true)
        ) {
            $sources[] = $network;
        }
    }
    if (!empty($sources) && ctype_digit($cmin) && ctype_digit($cmax)) {
        $rules[] = $base + [
            'protocol' => 'udp',
            'from' => implode(',', $sources),
            'to_port' => $cmin . ':' . $cmax,
            'descr' => 'os-sbc: carrier media relay',
        ];
    }

    return $rules;
}

/**
 * Media networks of the enabled trunks (ADR-SBC-0020), for the firewall.
 */
function sbc_media_networks(\OPNsense\SBC\SBC $model)
{
    $networks = [];
    foreach ($model->trunks->trunk->iterateItems() as $trunk) {
        if ((string)$trunk->enabled !== '1') {
            continue;
        }
        foreach ($trunk->media_networks->getValues() as $network) {
            $networks[] = (string)$network;
        }
    }
    return $networks;
}

/**
 * Registered by OPNsense's filter for every plugin with a <name>_firewall().
 * Priority 500000 sits after the admin's own interface rules, so a block
 * rule written by hand still wins.
 */
function sbc_firewall(\OPNsense\Firewall\Plugin $fw)
{
    $model = new \OPNsense\SBC\SBC();
    $general = $model->general;
    $settings = [];
    foreach (
        ['enabled', 'firewall_rules', 'external_interface', 'sip_port', 'rtp_port_min', 'rtp_port_max',
            'carrier_rtp_port_min', 'carrier_rtp_port_max', 'tls_enabled', 'tls_port'] as $key
    ) {
        $settings[$key] = (string)$general->$key;
    }
    $settings['media_networks'] = sbc_media_networks($model);
    foreach (sbc_firewall_rules($settings) as $rule) {
        $fw->registerFilterRule(500000, $rule);
    }
}

function sbc_services()
{
    $services = [];

    $model = new \OPNsense\SBC\SBC();
    if ((string)$model->general->enabled != '1') {
        return $services;
    }

    $configd = [
        'restart' => ['sbc restart'],
        'start' => ['sbc start'],
        'stop' => ['sbc stop'],
    ];

    $services[] = [
        'description' => gettext('SBC SIP proxy (Kamailio)'),
        'configd' => $configd,
        'name' => 'kamailio',
        'pidfile' => '/var/run/kamailio/kamailio.pid',
    ];

    $services[] = [
        'description' => gettext('SBC media relay (rtpproxy)'),
        'configd' => $configd,
        'name' => 'rtpproxy',
        'pidfile' => '/var/run/rtpproxy.pid',
    ];

    // Only when a trunk lists media networks (ADR-SBC-0020).
    if (!empty(sbc_media_networks($model))) {
        $services[] = [
            'description' => gettext('SBC carrier media relay (rtpproxy)'),
            'configd' => $configd,
            'name' => 'rtpproxy_carrier',
            'pidfile' => '/var/run/rtpproxy_carrier.pid',
        ];
    }

    return $services;
}

/**
 * Offers the SBC under System > Settings > Logging > Remote as "sbc", so
 * its lines, or only its alerts (level alert), can go to a remote syslog
 * server (DES-SBC-0004 section 7, RES-SBC-0007 F-13).
 */
/**
 * SIP over TLS (ADR-SBC-0021 D-5): OPNsense has no event for a changed
 * certificate, so check once an hour. The action does nothing when TLS is
 * off or the certificate is unchanged.
 */
function sbc_cron()
{
    $jobs = [];
    $model = new \OPNsense\SBC\SBC();
    if ((string)$model->general->enabled === '1' && (string)$model->general->tls_enabled === '1') {
        $jobs[]['autocron'] = ['/usr/local/sbin/configctl sbc reload_tls', '17'];
    }
    return $jobs;
}

function sbc_syslog()
{
    $logfacilities = [];
    $logfacilities['sbc'] = ['facility' => ['kamailio', 'rtpproxy', 'os-sbc']];
    return $logfacilities;
}

/**
 * HA (ADR-SBC-0023 point 6): the SBC's settings sync to the backup under
 * System > High Availability, as "SBC (os-sbc)". After a sync the backup
 * restarts these services, which setup.sh turns into "stay stopped" there.
 * The virtual IPs the SBC uses sync with OPNsense's own section.
 */
function sbc_xmlrpc_sync()
{
    return [[
        'description' => gettext('SBC (os-sbc)'),
        'section' => 'OPNsense.SBC',
        'id' => 'sbc',
        'services' => ['kamailio', 'rtpproxy', 'rtpproxy_carrier'],
    ]];
}
