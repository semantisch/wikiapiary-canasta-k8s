<?php
// Run through maintenance/run.php eval on the isolated restored database.
$services = \MediaWiki\MediaWikiServices::getInstance();
$db = $services->getConnectionProvider()->getPrimaryDatabase();
if ( !str_contains( $GLOBALS['wgServer'], 'localhost' ) ) {
    throw new RuntimeException( 'This inventory requires isolated staging' );
}
$result = [ 'generator' => MW_VERSION, 'content' => [], 'hash_samples' => [] ];
foreach ( [ 'page' => 'page_id', 'revision' => 'rev_id' ] as $table => $key ) {
    $result['content'][$table] = (array)$db->query(
        "SELECT COUNT(*) AS records, MAX($key) AS last_id FROM $table", __METHOD__
    )->fetchObject();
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
