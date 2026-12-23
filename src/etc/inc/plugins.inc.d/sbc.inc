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
 * @param array $settings general settings: enabled, firewall_rules,
 *                        external_interface, sip_port, rtp_port_min, rtp_port_max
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

    return [
        $base + ['protocol' => 'tcp/udp', 'to_port' => $sip, 'descr' => 'os-sbc: SIP'],
        $base + ['protocol' => 'udp', 'to_port' => $min . ':' . $max, 'descr' => 'os-sbc: media relay'],
    ];
}

/**
 * Registered by OPNsense's filter for every plugin with a <name>_firewall().
 * Priority 500000 sits after the admin's own interface rules, so a block
 * rule written by hand still wins.
 */
function sbc_firewall(\OPNsense\Firewall\Plugin $fw)
{
    $general = (new \OPNsense\SBC\SBC())->general;
    $settings = [];
    foreach (['enabled', 'firewall_rules', 'external_interface', 'sip_port', 'rtp_port_min', 'rtp_port_max'] as $key) {
        $settings[$key] = (string)$general->$key;
    }
    foreach (sbc_firewall_rules($settings) as $rule) {
        $fw->registerFilterRule(500000, $rule);
    }
}

function sbc_services()
{
    $services = [];

    if ((string)(new \OPNsense\SBC\SBC())->general->enabled != '1') {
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

    return $services;
}

/**
 * Offers the SBC under System > Settings > Logging > Remote as "sbc", so
 * its lines, or only its alerts (level alert), can go to a remote syslog
 * server (DES-SBC-0004 section 7, RES-SBC-0007 F-13).
 */
function sbc_syslog()
{
    $logfacilities = [];
    $logfacilities['sbc'] = ['facility' => ['kamailio', 'rtpproxy', 'os-sbc']];
    return $logfacilities;
}
