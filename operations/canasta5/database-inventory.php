<?php
// Run through maintenance/run.php eval on the isolated restored database.
$services = \MediaWiki\MediaWikiServices::getInstance();
$db = $services->getConnectionProvider()->getPrimaryDatabase();
$expectedHost = getenv( 'WIKIAPIARY_INVENTORY_DB_HOST' );
if ( $expectedHost !== false ) {
    if ( $GLOBALS['wgDBserver'] !== $expectedHost ) {
        throw new RuntimeException( 'Read-only inventory database host differs from the expected target' );
    }
} elseif ( !str_contains( $GLOBALS['wgServer'], 'localhost' ) ) {
    throw new RuntimeException( 'Production inventory requires an explicit expected database host' );
}
$result = [ 'generator' => MW_VERSION, 'content' => [], 'hash_samples' => [], 'search_samples' => [] ];
$categoryJoin = '';
$categoryCondition = "c.cl_to='Website'";
if ( !$db->fieldExists( 'categorylinks', 'cl_to', __METHOD__ ) ) {
    $categoryJoin = 'JOIN linktarget ct ON ct.lt_id=c.cl_target_id';
    $categoryCondition = "ct.lt_namespace=14 AND ct.lt_title='Website'";
}
$result['content']['website_category'] = (array)$db->query(
    "SELECT COUNT(*) AS records, MAX(c.cl_from) AS last_id FROM categorylinks c $categoryJoin WHERE $categoryCondition", __METHOD__
)->fetchObject();
foreach ( [ 'page' => 'page_id', 'revision' => 'rev_id', 'searchindex' => 'si_page' ] as $table => $key ) {
    $result['content'][$table] = (array)$db->query(
        "SELECT COUNT(*) AS records, MAX($key) AS last_id FROM $table", __METHOD__
    )->fetchObject();
}
$lastSearch = (int)$result['content']['searchindex']['last_id'];
for ( $range = 1; $range <= 10; $range++ ) {
    $start = (int)floor( $lastSearch * $range / 11 );
    foreach ( $db->query( "SELECT si_page, SHA2(CONCAT(si_title,0x00,si_text),256) AS digest FROM searchindex WHERE si_page >= $start ORDER BY si_page LIMIT 20", __METHOD__ ) as $row ) {
        $result['search_samples'][(int)$row->si_page] = $row->digest;
    }
}
$last = (int)$db->query( 'SELECT MAX(smw_id) AS n FROM smw_object_ids', __METHOD__ )->fetchObject()->n;
for ( $range = 1; $range <= 10; $range++ ) {
    $start = max( 10000, (int)floor( $last * $range / 11 ) );
    foreach ( $db->query( "SELECT * FROM smw_object_ids WHERE smw_id >= $start ORDER BY smw_id LIMIT 20", __METHOD__ ) as $row ) {
        $row = (array)$row;
        $id = (int)$row['smw_id'];
        $hash = (string)$row['smw_hash'];
        $row['smw_hash'] = strlen( $hash ) === 40 && ctype_xdigit( $hash ) ? strtolower( $hash ) : bin2hex( $hash );
        foreach ( $row as $key => $value ) {
            if ( $key !== 'smw_hash' && is_string( $value ) ) {
                $row[$key] = base64_encode( $value );
            }
        }
        $result['hash_samples'][$id] = $row;
    }
}
echo json_encode( $result, JSON_UNESCAPED_SLASHES | JSON_THROW_ON_ERROR ) . "\n";
